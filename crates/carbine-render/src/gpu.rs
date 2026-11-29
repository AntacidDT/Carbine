use std::collections::HashMap;
use std::sync::OnceLock;

use bytemuck::{Pod, Zeroable};
use carbine_core::{
    DrawItem, LampItem, Light, LightType, MAX_LAMPS, MeshData, MeshHandle, ParticleItem,
    ParticleShape, Scene, Sky,
};
use glam::{Mat4, Vec3};
use wgpu::util::DeviceExt;

/// The world pass: one directional light and as many lamps as the register holds,
/// over an optional skin, mixed toward the color of the air by how far each pixel
/// stands from the eyes. A face that points away from the sun keeps its color at
/// ambient brightness, which is what makes a cube read as a solid.
///
/// Everything the light quality can switch off is switched off by a zero in a
/// uniform, and a zero leaves this exact arithmetic alone: the bare lambert term
/// `ambient + (1 - ambient) * facing` is what `low` draws, pixel for pixel, because
/// `shade` is one, the sky fill is none and there is no sheen to add. The light type
/// never reaches that arithmetic either: it only weaves the readings out of a cast,
/// and the lowest rung has no cast to weave. A frame with no lamps in it adds nothing
/// at all, and the sun as the world was born with it is exactly white.
const WORLD_SHADER: &str = r#"
const LAMP_REGISTER: i32 = 8;
const PI: f32 = 3.1415927;

struct Uniforms {
    view_proj: mat4x4<f32>,
    model: mat4x4<f32>,
    light_view: mat4x4<f32>,
    zenith: vec4<f32>,
    horizon: vec4<f32>,
    color: vec4<f32>,
    sun: vec4<f32>,
    fog: vec4<f32>,
    eyes: vec4<f32>,
    casting: vec4<f32>,
    sheen: vec4<f32>,
    tint: vec4<f32>,
    skinned: f32,
    blocky: f32,
    tile: f32,
    latlong: f32,
    extent: vec3<f32>,
    /// 1 for a live video frame: its texels are shown as they are, unlit and unfogged.
    video: f32,
};

/// The lamps this frame is lit by, nearest the eyes first. A lamp is a place, how
/// far its light reaches, what color it throws and how strongly, and whether its
/// edge is run straight or laid in blocks.
struct Lamp {
    at: vec4<f32>,
    tint: vec4<f32>,
};

struct Lights {
    /// How many lamps are in the register. Nothing past it is read.
    head: vec4<f32>,
    lamps: array<Lamp, LAMP_REGISTER>,
};

@group(0) @binding(0) var<uniform> uniforms: Uniforms;
@group(0) @binding(1) var skin_sampler: sampler;
@group(0) @binding(2) var skin: texture_2d<f32>;
@group(0) @binding(3) var cast_map: texture_depth_2d;
@group(0) @binding(4) var cast_sampler: sampler_comparison;
@group(0) @binding(5) var<uniform> lights: Lights;
/// The same skin, wrapping instead of clamping, for a face measured in more than one
/// tile of it.
@group(0) @binding(6) var tiled: sampler;

struct Pixel {
    @builtin(position) clip: vec4<f32>,
    @location(0) normal: vec3<f32>,
    @location(1) uv: vec2<f32>,
    @location(2) world: vec3<f32>,
    @location(3) sunside: vec4<f32>,
    @location(4) spread: f32,
};

/// The two local axes a face's authored u and v run along, in that order. It is the
/// order the primitives' corners are written in, so a tile lies the way the mesh was
/// authored rather than the way the maths finds easiest.
///
/// A face only ever needs its two axes, not which way along them the picture runs: a
/// tile is a square, so the side of a cube whose u climbs away from the sun and the side
/// whose u climbs towards it are measured the same way, which is what makes courses of
/// brick meet at the corner instead of one wall's running up and its neighbor's across.
fn face_axes(normal: vec3<f32>) -> vec2<u32> {
    let across = abs(normal);
    if (across.x > across.y && across.x > across.z) {
        return vec2<u32>(1u, 2u);
    }
    if (across.y > across.z) {
        return vec2<u32>(0u, 2u);
    }
    return vec2<u32>(0u, 1u);
}

/// How far the mesh reaches along each local axis, in meters: the extent is the shape's
/// own, the column of the model matrix is what this node made of it.
fn reach() -> vec3<f32> {
    return uniforms.extent * vec3<f32>(
        length(uniforms.model[0].xyz),
        length(uniforms.model[1].xyz),
        length(uniforms.model[2].xyz),
    );
}

/// How far this face's two axes hold in tiles of picture, which is the only measure of
/// how much of its skin is laid beside itself.
fn tiles(normal: vec3<f32>) -> vec2<f32> {
    let meters = reach();
    if (uniforms.latlong > 0.5) {
        // A shell has no faces to measure: its u runs once around the equator and its
        // v once from pole to pole, so what a tile covers is the arc it lies along.
        return vec2<f32>(meters.x + meters.y, meters.z) * (PI / 2.0 / uniforms.tile);
    }
    let axes = face_axes(normal);
    return vec2<f32>(meters[axes.x], meters[axes.y]) / uniforms.tile;
}

/// One tile of the skin covers `tile` meters of the object, so the face is measured
/// along its own two axes and the tile laid once per meter of each. That is what keeps
/// a picture the size it was painted for on a wall twice as long as it is tall, instead
/// of stretching it over the difference. Nil leaves the mesh's own numbers alone,
/// which is how a model's UVs reach the screen as the file drew them.
fn laid(uv: vec2<f32>, normal: vec3<f32>) -> vec2<f32> {
    if (uniforms.tile <= 0.0) {
        return uv;
    }
    return uv * tiles(normal);
}

/// How much of the running-in a surface is asked to wear: a face that holds one picture
/// is that picture and needs nothing done to it, and every further tile laid beside it
/// asks for more, which is all settled by the second one.
fn spread(normal: vec3<f32>) -> f32 {
    if (uniforms.tile <= 0.0) {
        return 0.0;
    }
    let across = tiles(normal);
    return saturate(max(across.x, across.y) - 1.0);
}

@vertex
fn versus(
    @location(0) position: vec3<f32>,
    @location(1) normal: vec3<f32>,
    @location(2) uv: vec2<f32>,
) -> Pixel {
    var pixel: Pixel;
    let place = uniforms.model * vec4<f32>(position, 1.0);
    pixel.clip = uniforms.view_proj * place;
    pixel.world = place.xyz;
    pixel.normal = normalize((uniforms.model * vec4<f32>(normal, 0.0)).xyz);
    pixel.uv = laid(uv, normal);
    pixel.sunside = uniforms.light_view * place;
    pixel.spread = spread(normal);
    return pixel;
}

/// A number rolled for a whole-number point, which is what a field is built out of.
fn rolled(at: vec2<f32>) -> f32 {
    return fract(sin(dot(at, vec2<f32>(127.1, 311.7))) * 43758.5453);
}

/// A number from the four whole-number corners around a point, mixed along a ramp that
/// flattens at both ends, which is the cheapest picture of a field that wanders.
fn field(at: vec2<f32>) -> f32 {
    let cell = floor(at);
    let inside = at - cell;
    let ramp = inside * inside * inside * (inside * (inside * 6.0 - 15.0) + 10.0);
    let low = mix(rolled(cell), rolled(cell + vec2<f32>(1.0, 0.0)), ramp.x);
    let high = mix(
        rolled(cell + vec2<f32>(0.0, 1.0)),
        rolled(cell + vec2<f32>(1.0, 1.0)),
        ramp.x,
    );
    return mix(low, high, ramp.y);
}

/// A picture laid down again beside itself, unchanged, is the look of a sheet of
/// stickers rather than a wall. So each repeat is nudged off its lattice and worn to a
/// different tone, both read out of `field` at periods that are not the tile's own: the
/// surface only comes back to where it started every several tiles, and by then the
/// courses have slid against their neighbors enough that nothing lines up. The maths
/// runs in the mesh's own picture space rather than in the world, so a surface keeps its
/// look when the thing wearing it moves, and a face of one picture is left exactly as it
/// was drawn.
fn repeated(at: vec2<f32>, running_in: f32) -> vec4<f32> {
    var bent = at;
    var worn = 1.0;
    if (running_in > 0.0) {
        bent = at + (vec2<f32>(
            field(at * 0.4 + vec2<f32>(7.3, 2.1)),
            field(at * 0.33 + vec2<f32>(3.7, 9.4)),
        ) - 0.5) * 0.18 * running_in;
        worn = mix(1.0, 0.86 + 0.28 * field(at * 0.21 + vec2<f32>(1.6, 5.2)), running_in);
    }
    // Sample after reconvergence so mip derivatives remain valid at face boundaries.
    let picture = textureSample(skin, tiled, bent);
    return vec4<f32>(picture.rgb * worn, picture.a);
}

/// A picture that repeats is read through a wrapping sampler, because a `fract` in the
/// maths would take the choice of mip level away from the card and that is what blurs a
/// tile lying at an angle. A face of one tile never leaves the picture, so it keeps the
/// clamp it has always been read with, pixel for pixel.
fn sampled(at: vec2<f32>, running_in: f32) -> vec4<f32> {
    if (uniforms.skinned < 0.5) {
        return vec4<f32>(1.0);
    }
    if (uniforms.tile > 0.0) {
        return repeated(at, running_in);
    }
    return textureSample(skin, skin_sampler, at);
}

/// How much of the sun this pixel is standing in. The cast is the world seen from
/// the sun, so a pixel the sun's own picture cannot reach is behind something.
///
/// `casting.z` is how many readings the edge of a shade is smoothed with, and zero of
/// them is a rung that casts nothing: the arithmetic after it is then exactly the
/// unshadowed one.
///
/// Both light types take the same readings out of the same picture, because which one
/// a shade's edge is is a look and not a cost. A straight edge weaves them: every
/// reading blends the texels around where it falls, the spiral is laid a texel apart
/// and started at an angle the pixel's own place on the screen picks, the outer
/// readings count for less than the one the pixel stands on, and a shade that runs to
/// the end of the cast's picture is taken off along the way. A blocky edge does none
/// of that: it reads the single texel it stands on, the same handful in every pixel,
/// weighed alike, and the border of the picture is where the shade stops.
fn shade(pixel: Pixel, face: vec3<f32>) -> f32 {
    let taps = i32(uniforms.casting.z);
    if (taps < 1) {
        return 1.0;
    }

    let blocky = uniforms.blocky > 0.5;
    let texel = uniforms.casting.x;
    let on = pixel.sunside.xyz / pixel.sunside.w;
    // The cast is a picture, so its first row is the top of the light's view, which
    // is where the light's +y points: v runs the other way up from the axes.
    var at = vec2<f32>(on.x * 0.5 + 0.5, 0.5 - on.y * 0.5);
    // Outside the cast the sun simply did not look this way, which is light.
    if (at.x < 0.0 || at.x > 1.0 || at.y < 0.0 || at.y > 1.0) {
        return 1.0;
    }
    if (blocky) {
        // The middle of the one texel this pixel stands on: four of the same texel is
        // one texel, which is the block the whole picture is made of.
        at = floor(at / texel) * texel + vec2<f32>(texel * 0.5);
    }

    // A pixel at the front of its own face would otherwise shade itself, so the
    // reading is asked for a little further back than the depth it landed on. The
    // light's picture is already in the 0..1 the cast stores, so it needs no flip.
    //
    // A face tilted to the sun keeps changing depth across the cast, and a reading
    // that only leans back a fixed little loses the tilt: a floor at afternoon would
    // shade itself. How far to lean is therefore the depth the surface moves over the
    // widest reach of the blur, which is the tangent of that tilt times the texels.
    let toward = max(dot(face, uniforms.sun.xyz), 0.05);
    let tilt = sqrt(1.0 - toward * toward) / toward;
    let depth = on.z - (uniforms.casting.w + texel * tilt * f32(taps));

    // Taps laid on a golden-angle spiral, so a wider blur costs no clumping.
    var started = 0.0;
    if (!blocky) {
        // Turned by where the pixel stands in the cast, drifting slowly across it,
        // rather than by a throw of the dice on where it stands on the screen: one
        // handful laid in every pixel repeats its own shape down the whole length of
        // an edge, and a handful turned at random per pixel answers a different
        // question in every pixel, which is a grain and not a fade. Turned slowly
        // instead, a pixel and its neighbors weigh nearly the same readings, so the
        // shade runs down smoothly, and by the far side of the picture the spiral has
        // come round and no two edges are laid alike.
        started = fract(at.x * 3.7 + at.y * 2.3) * 6.2831853;
    }

    var lit = 0.0;
    var weighed = 0.0;
    // A woven disc is a texel across per reading rather than as wide as the reading
    // count, because readings further apart than the picture they are taken out of
    // answer nothing about each other: every pixel then weighs a different handful
    // and a shade that should fade arrives speckled. The same count laid a texel
    // apart still covers the blur the cast has room to hold, and a rung with more
    // texels in it weaves a finer edge instead of a wider noisy one. A blocky handful
    // stays as wide as it always was: its steps come from the single texel it stands
    // on, not from the reach of the readings around it.
    let wide = select(texel * sqrt(f32(taps)), texel * f32(taps), blocky);
    for (var i: i32 = 0; i < taps; i = i + 1) {
        let room = sqrt((f32(i) + 0.5) / f32(taps));
        let turned = started + f32(i) * 2.3999632;
        let where_ = at + vec2<f32>(cos(turned), sin(turned)) * (wide * room);
        // A reading out at the rim of the blur only reaches the sun a few texels
        // further off, so it is let count for less than the one the pixel stands on
        // and the shade fades into the light instead of arriving in it.
        let weight = select(exp(-3.0 * room * room), 1.0, blocky);
        lit = lit + textureSampleCompareLevel(cast_map, cast_sampler, where_, depth) * weight;
        weighed = weighed + weight;
    }

    let inshade = lit / weighed;
    if (blocky) {
        return inshade;
    }
    // The last texel of the cast's picture is not the end of the world, so a shade
    // that runs that far is taken off across it rather than cut straight by it.
    let lip = min(min(at.x, 1.0 - at.x), min(at.y, 1.0 - at.y));
    return mix(1.0, inshade, clamp(lip / texel, 0.0, 1.0));
}

/// What the lamps add to this pixel. Each one lights the face that is squared at it,
/// thinned by how far into the lamp's reach the pixel stands, so a lamp adds nothing
/// past the end of its reach and nothing at all when the register is empty.
///
/// A lamp hides nothing behind anything: it has no picture of the world taken from
/// its own side, so a face that stands in the sun's shade still catches the lamp that
/// reaches it, which is what a light in a doorway is.
///
/// A straight lamp runs its thinning smooth. A blocky one takes it in four steps,
/// which is the same look `blocky` lays a shade's edge in, and whether this lamp is
/// one or the other was answered by the core before the register was filled.
fn lamp_light(pixel: Pixel, face: vec3<f32>) -> vec3<f32> {
    var glow = vec3<f32>(0.0);
    for (var i: i32 = 0; i < i32(lights.head.x); i = i + 1) {
        let lamp = lights.lamps[i];
        let toward = lamp.at.xyz - pixel.world;
        let span = length(toward);
        let within = clamp(1.0 - span / max(lamp.at.w, 0.001), 0.0, 1.0);
        let shape = select(within, floor(within * 4.0) / 4.0, lamp.tint.a > 0.5);
        let facing = max(dot(face, toward / max(span, 0.001)), 0.0);
        glow = glow + lamp.tint.rgb * facing * shape * shape;
    }
    return glow;
}

@fragment
fn fragment(pixel: Pixel) -> @location(0) vec4<f32> {
    // Images are stored top row first and mesh v grows upward, so v is flipped.
    let skin = sampled(vec2<f32>(pixel.uv.x, 1.0 - pixel.uv.y), pixel.spread);
    // A film is a picture, not a surface: lighting and fog would tint it.
    if (uniforms.video > 0.5) {
        return vec4<f32>(skin.rgb * uniforms.color.rgb, uniforms.color.a * skin.a);
    }
    let base = mix(uniforms.color.rgb, skin.rgb * uniforms.color.rgb, uniforms.skinned);
    let face = normalize(pixel.normal);
    let facing = max(dot(face, uniforms.sun.xyz), 0.0);
    let away = shade(pixel, face);
    let sunlit = (1.0 - uniforms.sun.w) * facing * away;
    // At `low` this stays the same scalar ambient it always was; from `medium` up
    // the light the sun leaves out comes from the backdrop over the face's head.
    let dome = mix(uniforms.horizon.rgb, uniforms.zenith.rgb, clamp(face.z, 0.0, 1.0));
    let ambient = mix(vec3<f32>(uniforms.sun.w), dome, uniforms.sheen.y);
    // The sun's own color and strength, which is one for one as the world was born
    // with it: white light at the brightness a new sun carries.
    let lit = ambient + uniforms.tint.rgb * vec3<f32>(sunlit) + lamp_light(pixel, face);
    // The sun coming back off a face that is squared at it, which is what a wet
    // or polished thing is. It is shut at `low` as well, and zero of it is nothing.
    let eye = normalize(uniforms.eyes.xyz - pixel.world);
    let turned = normalize(uniforms.sun.xyz + eye);
    let glossy = pow(max(dot(face, turned), 0.0), 24.0) * uniforms.sheen.x * away;
    // Fog is the air rather than anything falling through it, so it is a distance
    // rather than a shape: every meter between the pixel and the eyes takes some of
    // the picture away. A density of zero leaves the color exactly as it was lit.
    let distance = length(pixel.world - uniforms.eyes.xyz);
    let veil = 1.0 - exp(-max(uniforms.fog.w, 0.0) * distance);
    let shaded = base * lit + vec3<f32>(glossy);
    let tinted = mix(shaded, uniforms.fog.xyz, clamp(veil, 0.0, 1.0));
    return vec4<f32>(tinted, uniforms.color.a * mix(1.0, skin.a, uniforms.skinned));
}
"#;

/// The same world shader with a per-instance model and tint. One draw call serves
/// every copy of a mesh instead of one draw call (and one bind group) per object.
static WORLD_INSTANCED_SHADER: OnceLock<String> = OnceLock::new();

fn instanced_world_shader() -> &'static str {
    WORLD_INSTANCED_SHADER
        .get_or_init(|| {
            WORLD_SHADER
                .replace(
                    "@group(0) @binding(0) var<uniform> uniforms: Uniforms;",
                    "@group(0) @binding(0) var<uniform> uniforms: Uniforms;\n\
                     struct Instance { model: mat4x4<f32>, tint: vec4<f32> };\n\
                     @group(1) @binding(0) var<storage, read> instances: array<Instance>;",
                )
                .replace(
                    "    @location(4) spread: f32,\n};",
                    "    @location(4) spread: f32,\n    @location(5) tint: vec4<f32>,\n};",
                )
                .replace(
                    "    @location(2) uv: vec2<f32>,\n) -> Pixel {",
                    "    @location(2) uv: vec2<f32>,\n    @builtin(instance_index) iid: u32,\n) -> Pixel {",
                )
                .replace("uniforms.model", "mat4x4<f32>(1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)")
                .replace(
                    "    let place = mat4x4<f32>(1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0) * vec4<f32>(position, 1.0);",
                    "    let place = instances[iid].model * vec4<f32>(position, 1.0);",
                )
                .replace(
                    "    pixel.normal = normalize((mat4x4<f32>(1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0) * vec4<f32>(normal, 0.0)).xyz);",
                    "    pixel.normal = normalize((instances[iid].model * vec4<f32>(normal, 0.0)).xyz);",
                )
                .replace(
                    "    pixel.spread = spread(normal);",
                    "    pixel.spread = spread(normal);\n    pixel.tint = instances[iid].tint;",
                )
                .replace("uniforms.color", "pixel.tint")
        })
        .as_str()
}

/// One copy of a mesh: the model matrix and the tint a script wrote.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct InstanceRow {
    model: [[f32; 4]; 4],
    tint: [f32; 4],
}

/// The world seen from the sun, with nothing written but depth. This is the
/// picture the shade is read out of afterwards.
const CAST_SHADER: &str = r#"
struct CastUniforms {
    light_view: mat4x4<f32>,
    model: mat4x4<f32>,
};

@group(0) @binding(0) var<uniform> uniforms: CastUniforms;

@vertex
fn versus(
    @location(0) position: vec3<f32>,
    @location(1) normal: vec3<f32>,
    @location(2) uv: vec2<f32>,
) -> @builtin(position) vec4<f32> {
    return uniforms.light_view * uniforms.model * vec4<f32>(position, 1.0);
}
"#;

/// The backdrop: one triangle over the whole frame, shaded by unprojecting the
/// pixel back into a world direction, so the same maths serves both camera
/// modes.
const SKY_SHADER: &str = r#"
struct SkyUniforms {
    inverse_view_proj: mat4x4<f32>,
    zenith: vec4<f32>,
    horizon: vec4<f32>,
    viewport: vec2<f32>,
    noise: f32,
    _pad: f32,
};

@group(0) @binding(0) var<uniform> uniforms: SkyUniforms;

@vertex
fn versus(@builtin(vertex_index) index: u32) -> @builtin(position) vec4<f32> {
    // (-1, -1), (3, -1), (-1, 3) covers the frame with a single triangle.
    let x = f32(index & 1u) * 4.0 - 1.0;
    let y = f32((index >> 1u) & 1u) * 4.0 - 1.0;
    return vec4<f32>(x, y, 0.0, 1.0);
}

/// The dust the gradient is carried in, laid on the same lattice the core's noise
/// field is laid on: a value at every whole number and the eight around a point,
/// blended by how close the point is. A pixel and its neighbors therefore answer
/// nearly the same question, which is what a haze is, and the seam where two cells
/// meet is eased flat instead of creased.
fn corner(cell: vec3<f32>) -> f32 {
    let swept = sin(dot(cell, vec3<f32>(127.11, 311.7, 74.68))) * 43758.5453;
    return fract(swept);
}

fn haze(point: vec3<f32>) -> f32 {
    let cell = floor(point);
    let into = point - cell;
    let eased = into * into * (3.0 - 2.0 * into);
    var kept = 0.0;
    for (var layer: i32 = 0; layer < 2; layer = layer + 1) {
        for (var across: i32 = 0; across < 2; across = across + 1) {
            for (var side: i32 = 0; side < 2; side = side + 1) {
                let corner_at = vec3<f32>(f32(side), f32(across), f32(layer));
                let weigh = mix(1.0 - eased, eased, corner_at);
                kept = kept + corner(cell + corner_at) * weigh.x * weigh.y * weigh.z;
            }
        }
    }
    // Centered, because a dust that leans one way would tint the whole backdrop.
    return kept - 0.5;
}

@fragment
fn fragment(@builtin(position) window: vec4<f32>) -> @location(0) vec4<f32> {
    let ndc = vec2<f32>(
        window.x / uniforms.viewport.x * 2.0 - 1.0,
        1.0 - window.y / uniforms.viewport.y * 2.0,
    );
    let near = uniforms.inverse_view_proj * vec4<f32>(ndc, 0.0, 1.0);
    let far = uniforms.inverse_view_proj * vec4<f32>(ndc, 1.0, 1.0);
    let direction = normalize((far.xyz / far.w) - (near.xyz / near.w));

    // The world is z-up, so the dome opens along +z and anything at or below the
    // horizon keeps the horizon color.
    let height = clamp(direction.z, 0.0, 1.0);
    let tint = mix(uniforms.horizon.rgb, uniforms.zenith.rgb, pow(height, 0.45));
    // Kept to the direction rather than to the window, so the haze is a dome the
    // view turns through instead of a film of static pinned to the screen. Forty
    // cells across the sky's own radius puts a blob at a degree and a half wide,
    // which is some twenty pixels across an afternoon frame: far enough that the
    // eye reads it as the air, close enough that it still breaks up the banding a
    // long gradient leaves behind.
    let dust = haze(direction * 40.0) * uniforms.noise;
    return vec4<f32>(clamp(tint + vec3<f32>(dust), vec3<f32>(0.0), vec3<f32>(1.0)), 1.0);
}
"#;

/// A crowd: one instance per thing in the air, each a quad stood up to face the
/// eyes at its own world position. Unlike the veil above, this is geometry, so a
/// wall hides the rain behind it and a drop lands on the floor it was thrown off.
///
/// The core says where each thing is, how wide it is, which way it travels, and
/// what color it kept; how a streak, a chip and a mote each look is decided here.
const PARTICLE_SHADER: &str = r#"
struct ParticleUniforms {
    view_proj: mat4x4<f32>,
    right: vec4<f32>,
    up: vec4<f32>,
    fog: vec4<f32>,
    eyes: vec4<f32>,
};

@group(0) @binding(0) var<uniform> uniforms: ParticleUniforms;
@group(0) @binding(1) var skin_sampler: sampler;
@group(0) @binding(2) var skin: texture_2d<f32>;

struct Pixel {
    @builtin(position) clip: vec4<f32>,
    @location(0) local: vec2<f32>,
    @location(1) tint: vec4<f32>,
    @location(2) look: vec2<f32>,
    @location(3) world: vec3<f32>,
    @location(4) uv: vec2<f32>,
};

@vertex
fn versus(
    @location(0) corner: vec2<f32>,
    @location(1) place: vec4<f32>,
    @location(2) motion: vec4<f32>,
    @location(3) tint: vec4<f32>,
    @location(4) look: vec4<f32>,
) -> Pixel {
    // The long axis of a streak is the way it travels, seen from the eyes: a drop
    // falling towards the camera stays a dot and one crossing the frame is a line.
    let speed = length(motion.xyz);
    let screen = vec2<f32>(
        dot(motion.xyz, uniforms.right.xyz),
        dot(motion.xyz, uniforms.up.xyz),
    );
    var long = uniforms.up.xyz;
    var wide = uniforms.right.xyz;
    if (length(screen) > 1.0e-4 * max(speed, 1.0)) {
        let seen = length(screen);
        long = uniforms.right.xyz * (screen.x / seen) + uniforms.up.xyz * (screen.y / seen);
        wide = uniforms.right.xyz * (-screen.y / seen) + uniforms.up.xyz * (screen.x / seen);
    }

    let half = max(place.w, 0.0) * 0.5;
    let stretch = max(motion.w, 1.0);
    let offset = long * (corner.x * half * stretch) + wide * (corner.y * half);

    var pixel: Pixel;
    pixel.clip = uniforms.view_proj * vec4<f32>(place.xyz + offset, 1.0);
    pixel.local = corner;
    pixel.tint = tint;
    pixel.look = look.xy;
    pixel.world = place.xyz;
    // The quad's own x axis is the way the drop travels and y is across it, while an
    // image is stored top row first and read left to right, so the skin's across axis
    // is corner.y and its top edge sits at corner.x.
    pixel.uv = vec2<f32>(corner.y * 0.5 + 0.5, 0.5 - corner.x * 0.5);
    return pixel;
}

/// Coverage of a shape whose signed distance is `distance`, measured in the
/// shortest half of the quad. `fwidth` is what makes one feather one pixel,
/// however far away or tiny the thing is.
fn coverage(distance: f32) -> f32 {
    let feather = max(fwidth(distance), 1.0e-5);
    return 1.0 - smoothstep(-feather, feather, distance);
}

@fragment
fn fragment(pixel: Pixel) -> @location(0) vec4<f32> {
    // 0 a streak, 1 a chip, 2 a mote. The first two are boxes in the quad's own
    // axes, and a streak is a capsule running the length of its long axis.
    var distance = 1.0;
    if (pixel.look.x < 0.5) {
        let stretch = max(pixel.look.y, 1.0);
        let along = vec2<f32>(pixel.local.x * stretch, pixel.local.y);
        let core = vec2<f32>(stretch - 1.0, 0.0);
        let nearest = vec2<f32>(clamp(along.x, -core.x, core.x), 0.0);
        distance = length(along - nearest) - 1.0;
    } else if (pixel.look.x < 1.5) {
        distance = max(abs(pixel.local.x), abs(pixel.local.y)) - 1.0;
    } else {
        distance = length(pixel.local) - 1.0;
    }

    let skin = textureSample(skin, skin_sampler, pixel.uv);
    let base = pixel.tint.rgb * skin.rgb;
    // Fog is the air the crowd falls through, so a far drop is as washed out as a
    // far wall.
    let away = length(pixel.world - uniforms.eyes.xyz);
    let haze = clamp(1.0 - exp(-max(uniforms.fog.w, 0.0) * away), 0.0, 1.0);
    let tinted = mix(base, uniforms.fog.xyz, haze);
    return vec4<f32>(tinted, pixel.tint.a * skin.a * coverage(distance));
}
"#;

/// UI is drawn as a signed distance field over a quad, so a corner value or a
/// side count costs nothing to change and every edge is antialiased. It is
/// measured in pixels and never tested against the world's depth, which is why
/// a widget is always on top.
const UI_SHADER: &str = r#"
struct Uniforms {
    view_proj: mat4x4<f32>,
    model: mat4x4<f32>,
    color: vec4<f32>,
    size: vec2<f32>,
    corner: f32,
    sides: f32,
    outline: f32,
};

@group(0) @binding(0) var<uniform> uniforms: Uniforms;
@group(0) @binding(1) var picture_sampler: sampler;
@group(0) @binding(2) var picture: texture_2d<f32>;

struct Pixel {
    @builtin(position) clip: vec4<f32>,
    @location(0) local: vec2<f32>,
    @location(1) uv: vec2<f32>,
};

const PI: f32 = 3.14159265;

@vertex
fn versus(@location(0) position: vec3<f32>, @location(2) uv: vec2<f32>) -> Pixel {
    var pixel: Pixel;
    pixel.clip = uniforms.view_proj * uniforms.model * vec4<f32>(position, 1.0);
    pixel.local = vec2<f32>(position.x, position.y) * uniforms.size;
    pixel.uv = uv;
    return pixel;
}

/// Coverage of a shape whose signed distance is `distance`, in pixels, positive
/// outside. The field is in screen pixels, so a one pixel feather is exact.
fn coverage(distance: f32) -> f32 {
    return 1.0 - smoothstep(-0.5, 0.5, distance);
}

fn sd_round_box(p: vec2<f32>, half: vec2<f32>, radius: f32) -> f32 {
    let q = abs(p) - half + radius;
    return length(max(q, vec2<f32>(0.0))) + min(max(q.x, q.y), 0.0) - radius;
}

/// Distance to a regular polygon, positive outside, from its inradius. The point
/// is folded into the sector facing +x, so one edge answers for all of them.
fn sd_polygon(p: vec2<f32>, inradius: f32, sides: f32) -> f32 {
    let step = 2.0 * PI / sides;
    let radial = length(p);
    let bearing = atan2(p.y, p.x);
    let angle = bearing - floor(bearing / step + 0.5) * step;
    let q = vec2<f32>(radial * cos(angle), radial * sin(angle));
    let half_edge = inradius * tan(0.5 * step);
    let nearest = vec2<f32>(inradius, clamp(q.y, -half_edge, half_edge));
    let distance = length(q - nearest);
    return select(-distance, distance, q.x >= inradius);
}

@fragment
fn fragment(pixel: Pixel) -> @location(0) vec4<f32> {
    let half = max(uniforms.size * 0.5, vec2<f32>(0.0));
    let radius = max(uniforms.corner, 0.0);
    let sides = max(uniforms.sides, 3.0);

    var distance: f32;
    if (abs(sides - 4.0) < 0.5) {
        // A rectangle uses both axes; any other count is a regular polygon
        // whose points touch the shorter axis of the box.
        distance = sd_round_box(pixel.local, half, min(radius, min(half.x, half.y)));
    } else {
        let flat = min(half.x, half.y) * cos(PI / sides);
        let rounding = min(radius, flat);
        distance = sd_polygon(pixel.local, flat - rounding, sides) - rounding;
    }

    let fill = coverage(distance);
    let band = fill - coverage(distance + max(uniforms.outline, 0.0));
    // A plain shape binds a one-pixel white texture, so this is its old flat
    // color exactly. An image or a film binds the frame instead, tinted by the
    // element's color and clipped to its shape.
    let skin = textureSample(picture, picture_sampler, pixel.uv);
    return vec4<f32>(
        uniforms.color.rgb * skin.rgb,
        max(fill * uniforms.color.a * skin.a, band)
    );
}
"#;

/// Carbine black, the editor viewport background.
const CLEAR: wgpu::Color = wgpu::Color {
    r: 0.086,
    g: 0.082,
    b: 0.078,
    a: 1.0,
};

const DEPTH_FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Depth32Float;
const COPY_ROW_ALIGNMENT: u32 = 256;

/// How wide the cast is when the rung does not cast at all. The world shader never
/// reads a texel of it, but its layout still asks for a depth texture to be bound,
/// and one is the cheapest answer.
const BARE_CAST: u32 = 1;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Vertex {
    position: [f32; 3],
    normal: [f32; 3],
    uv: [f32; 2],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Uniforms {
    view_proj: [[f32; 4]; 4],
    model: [[f32; 4]; 4],
    /// The same world from the sun's side, which is what a shade is read out of.
    light_view: [[f32; 4]; 4],
    zenith: [f32; 4],
    horizon: [f32; 4],
    color: [f32; 4],
    sun: [f32; 4],
    fog: [f32; 4],
    eyes: [f32; 4],
    /// The cast: one texel in the picture, how far a soft edge reaches in texels,
    /// how many readings to take, and how far back the depth is read from. All
    /// zeroes is a rung that casts nothing. (`cast` is a reserved word in WGSL.)
    casting: [f32; 4],
    /// How much of the sun a face throws back, and how much of the light the sun
    /// leaves out comes from the backdrop. Both zero is the bare lambert world.
    sheen: [f32; 4],
    /// What the sun throws, color for color: the sun node's own color times how
    /// strongly it is lit. One for one is the daylight the world was born with, and
    /// nil in a color is that light switched off.
    tint: [f32; 4],
    skinned: f32,
    /// Whether the edge of a shade is laid in blocks instead of woven straight. One or
    /// nil, and a rung that casts nothing never reads it.
    blocky: f32,
    /// How many meters of the object one tile of its skin covers. Nil reads the mesh's
    /// own numbers, which is a model's UVs exactly as the file drew them.
    tile: f32,
    /// Whether the mesh is a shell whose picture wraps lat and long, like a sphere.
    latlong: f32,
    /// How far the mesh reaches along each of its own axes, at scale one.
    extent: [f32; 3],
    /// One for a live video frame, which is shown unlit.
    video: f32,
}

/// The world shader mirrors this field for field, and its `extent` is a `vec3` sitting
/// on a sixteen byte boundary exactly where this one does.
const _: () = assert!(std::mem::size_of::<Uniforms>() == 368);

/// The shader's own register is eight lamps wide, and no wider than the core's
/// handful of nearest ones.
const _: () = assert!(
    MAX_LAMPS == 8,
    "widen LAMP_REGISTER in the world shader too"
);

/// One lamp as the world shader reads it: where it stands and how far it reaches,
/// and what color it throws at how strong a rate and whether its edge is blocked.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct LampRow {
    at: [f32; 4],
    tint: [f32; 4],
}

impl LampRow {
    fn of(lamp: &LampItem) -> LampRow {
        LampRow {
            at: [lamp.at.x, lamp.at.y, lamp.at.z, lamp.reach],
            tint: [
                lamp.color[0] * lamp.brightness,
                lamp.color[1] * lamp.brightness,
                lamp.color[2] * lamp.brightness,
                f32::from(lamp.blocky),
            ],
        }
    }
}

/// The register the nearest handful of lamps is uploaded into. One buffer serves a
/// whole frame: every object in it is lit by the same lamps.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Lights {
    /// How many lamps the shader walks. The rest of the register is unread, so a
    /// frame with none of them in it adds exactly nothing.
    head: [f32; 4],
    lamps: [LampRow; MAX_LAMPS],
}

impl Lights {
    fn of(lamps: &[LampItem]) -> Lights {
        let blank = LampRow {
            at: [0.0; 4],
            tint: [0.0; 4],
        };
        let mut register = Lights {
            head: [lamps.len() as f32, 0.0, 0.0, 0.0],
            lamps: [blank; MAX_LAMPS],
        };
        for (slot, lamp) in register.lamps.iter_mut().zip(lamps) {
            *slot = LampRow::of(lamp);
        }
        register
    }
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct CastUniforms {
    light_view: [[f32; 4]; 4],
    model: [[f32; 4]; 4],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct SkyUniforms {
    inverse_view_proj: [[f32; 4]; 4],
    zenith: [f32; 4],
    horizon: [f32; 4],
    viewport: [f32; 2],
    noise: f32,
    _pad: f32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct UiUniforms {
    view_proj: [[f32; 4]; 4],
    model: [[f32; 4]; 4],
    color: [f32; 4],
    size: [f32; 2],
    corner: f32,
    sides: f32,
    outline: f32,
    _pad: [f32; 3],
}

/// What a crowd is drawn with: the same camera for every thing in it, plus the air
/// its drops are washed into.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct ParticleUniforms {
    view_proj: [[f32; 4]; 4],
    /// The world direction that is screen right, taken from the eyes' own view.
    right: [f32; 4],
    /// And screen up. A streak is turned to face the lens out of these two.
    up: [f32; 4],
    fog: [f32; 4],
    eyes: [f32; 4],
}

/// One thing in the air, as the crowd's instance buffer holds it.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct ParticleInstance {
    /// Where it stands, in meters, and how wide it is.
    place: [f32; 4],
    /// How fast and which way it travels, and how many widths a streak is long.
    motion: [f32; 4],
    tint: [f32; 4],
    /// Which shape to cut, how long the streak is, and how far the thing stands
    /// from the eyes - back to front is the order they are drawn in.
    look: [f32; 4],
}

impl ParticleInstance {
    fn of(item: &ParticleItem<'_>, eyes: Vec3) -> ParticleInstance {
        let code = match item.shape {
            ParticleShape::Streak => 0.0,
            ParticleShape::Square => 1.0,
            ParticleShape::Circle => 2.0,
        };
        let stretch = item.shape.stretch();
        ParticleInstance {
            place: [item.at.x, item.at.y, item.at.z, item.size],
            motion: [item.velocity.x, item.velocity.y, item.velocity.z, stretch],
            tint: [item.color[0], item.color[1], item.color[2], item.alpha],
            look: [code, stretch, (item.at - eyes).length(), 0.0],
        }
    }
}

/// How a pipeline draws: which shader, whether it is tested against depth, and
/// whether it binds a skin.
struct Spec {
    label: &'static str,
    source: &'static str,
    uniform_bytes: usize,
    /// A pipeline with no vertex buffer at all, used by the backdrop.
    fullscreen: bool,
    /// A pipeline whose second vertex buffer is one row per thing drawn, used by a
    /// crowd.
    instanced: bool,
    /// A world pipeline whose per-copy model and tint come from a storage buffer.
    world_instanced: bool,
    skinned: bool,
    /// Whether the pass it draws into carries a depth attachment.
    depth: bool,
    depth_write: bool,
    /// A pipeline with no fragment stage at all: it leaves nothing on the screen
    /// and only says where the world's surface is, which is all a cast needs.
    depth_only: bool,
}

const WORLD: Spec = Spec {
    label: "carbine world",
    source: WORLD_SHADER,
    uniform_bytes: std::mem::size_of::<Uniforms>(),
    fullscreen: false,
    instanced: false,
    world_instanced: false,
    skinned: true,
    depth: true,
    depth_write: true,
    depth_only: false,
};

/// Solid objects drawn together: one bind group and one draw per mesh.
const WORLD_INSTANCED: Spec = Spec {
    label: "carbine world instanced",
    source: "",
    uniform_bytes: std::mem::size_of::<Uniforms>(),
    fullscreen: false,
    instanced: false,
    world_instanced: true,
    skinned: true,
    depth: true,
    depth_write: true,
    depth_only: false,
};

/// Translucent objects blend over what is already in the frame, so they must not
/// claim the depth they land on.
const GLASS: Spec = Spec {
    label: "carbine glass",
    source: WORLD_SHADER,
    uniform_bytes: std::mem::size_of::<Uniforms>(),
    fullscreen: false,
    instanced: false,
    world_instanced: false,
    skinned: true,
    depth: true,
    depth_write: false,
    depth_only: false,
};

/// The world seen from the sun. Nothing is drawn in color here; the only thing
/// this pass leaves behind is the depth a shade is read out of.
const CAST: Spec = Spec {
    label: "carbine cast",
    source: CAST_SHADER,
    uniform_bytes: std::mem::size_of::<CastUniforms>(),
    fullscreen: false,
    instanced: false,
    world_instanced: false,
    skinned: false,
    depth: true,
    depth_write: true,
    depth_only: true,
};

const SKY: Spec = Spec {
    label: "carbine sky",
    source: SKY_SHADER,
    uniform_bytes: std::mem::size_of::<SkyUniforms>(),
    fullscreen: true,
    instanced: false,
    world_instanced: false,
    skinned: false,
    depth: true,
    depth_write: false,
    depth_only: false,
};

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct TextUniforms {
    view_proj: [[f32; 4]; 4],
    model: [[f32; 4]; 4],
    color: [f32; 4],
    outline_color: [f32; 4],
    distance: [f32; 4],
}

const TEXT_SHADER: &str = r#"
struct Uniforms {
    view_proj: mat4x4<f32>,
    model: mat4x4<f32>,
    color: vec4<f32>,
    outline_color: vec4<f32>,
    distance: vec4<f32>,
};
@group(0) @binding(0) var<uniform> uniforms: Uniforms;
@group(0) @binding(1) var font_sampler: sampler;
@group(0) @binding(2) var font: texture_2d<f32>;
struct Pixel {
    @builtin(position) clip: vec4<f32>,
    @location(0) uv: vec2<f32>,
};
@vertex
fn versus(@location(0) position: vec3<f32>, @location(2) uv: vec2<f32>) -> Pixel {
    var pixel: Pixel;
    pixel.clip = uniforms.view_proj * uniforms.model * vec4<f32>(position, 1.0);
    pixel.uv = uv;
    return pixel;
}
@fragment
fn fragment(pixel: Pixel) -> @location(0) vec4<f32> {
    let distance = (textureSample(font, font_sampler, pixel.uv).r - 0.5) * uniforms.distance.x;
    let antialias = max(fwidth(distance) * 0.5, 0.0001);
    let fill = smoothstep(-antialias, antialias, distance);
    let outer = smoothstep(-antialias, antialias, distance + uniforms.distance.y);
    let color = mix(uniforms.outline_color.rgb, uniforms.color.rgb, fill / max(outer, 0.0001));
    return vec4<f32>(color, outer * uniforms.color.a);
}
"#;

const TEXT: Spec = Spec {
    label: "carbine text",
    source: TEXT_SHADER,
    uniform_bytes: std::mem::size_of::<TextUniforms>(),
    fullscreen: false,
    instanced: false,
    world_instanced: false,
    skinned: true,
    depth: false,
    depth_write: false,
    depth_only: false,
};

const UI: Spec = Spec {
    label: "carbine ui",
    source: UI_SHADER,
    uniform_bytes: std::mem::size_of::<UiUniforms>(),
    fullscreen: false,
    instanced: false,
    world_instanced: false,
    // Every UI element binds a picture now: a white pixel for shapes, a skin or
    // a video frame for images and films.
    skinned: true,
    depth: false,
    depth_write: false,
    depth_only: false,
};

/// A crowd of drops: blended over the world it falls through, tested against its
/// depth so a wall hides what is behind it, and never claiming that depth itself.
const PARTICLES: Spec = Spec {
    label: "carbine particles",
    source: PARTICLE_SHADER,
    uniform_bytes: std::mem::size_of::<ParticleUniforms>(),
    fullscreen: false,
    instanced: true,
    world_instanced: false,
    skinned: true,
    depth: true,
    depth_write: false,
    depth_only: false,
};

#[derive(Debug, Clone)]
pub enum RenderError {
    NoAdapter(String),
    Device(String),
    Surface(String),
    Window(String),
    Readback(String),
}

impl std::fmt::Display for RenderError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::NoAdapter(detail) => write!(
                formatter,
                "no Vulkan adapter was available ({detail}); install a Vulkan driver"
            ),
            Self::Device(detail) => {
                write!(formatter, "the GPU refused to create a device: {detail}")
            }
            Self::Surface(detail) => write!(formatter, "the surface could not be used: {detail}"),
            Self::Window(detail) => write!(formatter, "no window is available: {detail}"),
            Self::Readback(detail) => write!(formatter, "pixel readback failed: {detail}"),
        }
    }
}

impl std::error::Error for RenderError {}

pub fn create_instance() -> wgpu::Instance {
    wgpu::Instance::new(wgpu::InstanceDescriptor {
        backends: wgpu::Backends::VULKAN,
        ..wgpu::InstanceDescriptor::new_without_display_handle()
    })
}

struct GpuMesh {
    vertex: wgpu::Buffer,
    index: wgpu::Buffer,
    index_count: u32,
}

struct VideoTexture {
    _texture: wgpu::Texture,
    view: wgpu::TextureView,
    width: u32,
    height: u32,
}

/// One cached skin. A still image holds its whole mip chain on the GPU; a flipbook
/// holds the level-zero blocks of every frame and swaps them into one texture as the
/// playhead advances, which keeps the shader and the bind group unchanged.
struct Skin {
    view: wgpu::TextureView,
    animation: Option<Animation>,
}

struct Animation {
    texture: wgpu::Texture,
    frames: Vec<Vec<u8>>,
    width: u32,
    height: u32,
    fps: f32,
    started: std::time::Instant,
    showing: usize,
}

struct Pipeline {
    pipeline: wgpu::RenderPipeline,
    layout: wgpu::BindGroupLayout,
    layout2: Option<wgpu::BindGroupLayout>,
    uniform_bytes: u64,
    /// One uniform buffer per draw slot, grown as the scene needs more. Reusing a
    /// single buffer for a whole frame would make every object read the last
    /// upload instead of its own.
    uniforms: Vec<wgpu::Buffer>,
    skinned: bool,
}

/// A GPU device plus the caches that keep a frame cheap: one vertex and index
/// buffer per mesh, one texture per image path, one pipeline per surface format.
pub struct Gpu {
    pub instance: wgpu::Instance,
    pub adapter: wgpu::Adapter,
    pub device: wgpu::Device,
    pub queue: wgpu::Queue,
    pub adapter_name: String,
    /// What kind of device this is and how much memory it owns, as far as the
    /// machine will say. The core sorts a light rung out of this.
    pub hardware: carbine_core::Gpu,
    sampler: wgpu::Sampler,
    /// The same skins again, read the way a tiled face needs: a picture that is laid
    /// once per meter walks off the edge of itself and has to come back on the other
    /// side, and wrapping is what keeps the card free to pick the mip it likes.
    tile_sampler: wgpu::Sampler,
    meshes: HashMap<MeshHandle, GpuMesh>,
    /// `None` records a skin that could not be read, so a broken file is opened
    /// once rather than once per frame.
    skins: HashMap<String, Option<Skin>>,
    /// The white pixel every untextured object is skinned with.
    plain: wgpu::TextureView,
    /// The frame a video node is showing, by node id. Frames are uploaded by the
    /// platform layer before a frame is drawn.
    videos: HashMap<u64, VideoTexture>,
    world: HashMap<wgpu::TextureFormat, Pipeline>,
    world_instanced: HashMap<wgpu::TextureFormat, Pipeline>,
    glass: HashMap<wgpu::TextureFormat, Pipeline>,
    casts: HashMap<wgpu::TextureFormat, Pipeline>,
    sky: HashMap<wgpu::TextureFormat, Pipeline>,
    particles: HashMap<wgpu::TextureFormat, Pipeline>,
    ui: HashMap<wgpu::TextureFormat, Pipeline>,
    text: HashMap<wgpu::TextureFormat, Pipeline>,
    text_cache: crate::text::Cache,
    /// The depth the sun sees: the world drawn from its side, at `0` texels on a
    /// side. A rung that casts nothing is held at one texel wide, so the map the
    /// rung above it needed is let go.
    cast: (u32, wgpu::Texture, wgpu::TextureView),
    /// Reads a pixel's own place in the cast and answers whether the sun reaches it.
    cast_sampler: wgpu::Sampler,
    /// The one quad every instanced drop is cut from, in its own axes.
    quad: GpuMesh,
    /// The instance buffer the crowd is uploaded into, kept and grown between
    /// frames so a steady rain never allocates again.
    crowd: Option<wgpu::Buffer>,
    /// The handful of lamps nearest the eyes, uploaded once a frame into a register
    /// every object in the frame reads.
    lamp_register: Option<wgpu::Buffer>,
}

impl Gpu {
    pub fn new(
        instance: wgpu::Instance,
        compatible_surface: Option<&wgpu::Surface<'_>>,
    ) -> Result<Self, RenderError> {
        let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
            compatible_surface,
            ..Default::default()
        }))
        .map_err(|error| RenderError::NoAdapter(error.to_string()))?;

        let name = {
            let info = adapter.get_info();
            format!("{} ({:?})", info.name, info.backend)
        };
        // Skins are BC7 blocks straight from the file, so a GPU that cannot read them
        // cannot show a Carbine scene at all. Saying so here beats a device error from
        // the first texture write.
        if !adapter
            .features()
            .contains(wgpu::Features::TEXTURE_COMPRESSION_BC)
        {
            return Err(RenderError::Device(format!(
                "{name} cannot decompress BC textures, which every packed Carbine skin needs"
            )));
        }
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("carbine"),
            required_features: wgpu::Features::TEXTURE_COMPRESSION_BC,
            ..Default::default()
        }))
        .map_err(|error| RenderError::Device(error.to_string()))?;

        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("carbine skin sampler"),
            address_mode_u: wgpu::AddressMode::ClampToEdge,
            address_mode_v: wgpu::AddressMode::ClampToEdge,
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            mipmap_filter: wgpu::MipmapFilterMode::Linear,
            ..Default::default()
        });
        let plain = upload_rgba(&device, &queue, "carbine plain skin", 1, 1, &[255; 4]);
        let tile_sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("carbine tiling sampler"),
            address_mode_u: wgpu::AddressMode::Repeat,
            address_mode_v: wgpu::AddressMode::Repeat,
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            mipmap_filter: wgpu::MipmapFilterMode::Linear,
            ..Default::default()
        });
        let quad = unit_quad(&device);
        let cast_sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("carbine cast sampler"),
            address_mode_u: wgpu::AddressMode::ClampToEdge,
            address_mode_v: wgpu::AddressMode::ClampToEdge,
            // A pixel is standing in the sun when it is no further from the sun
            // than the surface the cast found where it is.
            compare: Some(wgpu::CompareFunction::LessEqual),
            // A straight edge asks the card to weigh the four texels around each
            // reading instead of taking the nearest one; `blocky` still gets its
            // single texel, because it reads from the middle of one.
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });
        let cast = make_cast(&device, BARE_CAST);
        let hardware = crate::device::describe(&adapter);

        Ok(Self {
            instance,
            adapter,
            device,
            queue,
            adapter_name: name,
            hardware,
            sampler,
            tile_sampler,
            meshes: HashMap::new(),
            skins: HashMap::new(),
            plain,
            videos: HashMap::new(),
            world: HashMap::new(),
            world_instanced: HashMap::new(),
            glass: HashMap::new(),
            casts: HashMap::new(),
            sky: HashMap::new(),
            particles: HashMap::new(),
            ui: HashMap::new(),
            text: HashMap::new(),
            text_cache: crate::text::Cache::default(),
            cast,
            cast_sampler,
            quad,
            crowd: None,
            lamp_register: None,
        })
    }

    pub fn adapter(&self) -> &str {
        &self.adapter_name
    }

    /// The device this renderer drew on, as the core wants it.
    pub fn hardware(&self) -> carbine_core::Gpu {
        self.hardware
    }

    /// A surface format that passes our sRGB colors straight through.
    pub fn pick_format(
        &self,
        surface: &wgpu::Surface<'_>,
    ) -> Result<wgpu::TextureFormat, RenderError> {
        let capabilities = surface.get_capabilities(&self.adapter);
        let plain = [
            wgpu::TextureFormat::Bgra8Unorm,
            wgpu::TextureFormat::Rgba8Unorm,
        ];
        capabilities
            .formats
            .iter()
            .find(|format| plain.contains(format))
            .or_else(|| capabilities.formats.first())
            .copied()
            .ok_or_else(|| RenderError::Surface("the window supports no color format".into()))
    }

    /// How the swap chain is allowed to run. Synced means the screen decides, so
    /// every frame waits for its refresh. Unlocked prefers the queued mailbox,
    /// which draws as fast as it can without tearing, and takes immediate when the
    /// compositor will not queue; a desktop that offers neither keeps waiting,
    /// because a tear is worse than a rate the machine never had anyway.
    pub fn pick_present_mode(&self, surface: &wgpu::Surface<'_>, sync: bool) -> wgpu::PresentMode {
        if sync {
            return wgpu::PresentMode::Fifo;
        }
        let offered = surface.get_capabilities(&self.adapter).present_modes;
        [wgpu::PresentMode::Mailbox, wgpu::PresentMode::Immediate]
            .iter()
            .find(|mode| offered.contains(mode))
            .copied()
            .unwrap_or(wgpu::PresentMode::Fifo)
    }

    pub fn configure_surface(
        &self,
        surface: &wgpu::Surface<'_>,
        format: wgpu::TextureFormat,
        width: u32,
        height: u32,
        present_mode: wgpu::PresentMode,
    ) -> wgpu::SurfaceConfiguration {
        let mut config = surface
            .get_default_config(&self.adapter, width.max(1), height.max(1))
            .expect("the surface lost its configuration options");
        config.format = format;
        config.usage = wgpu::TextureUsages::RENDER_ATTACHMENT;
        config.present_mode = present_mode;
        surface.configure(&self.device, &config);
        config
    }

    /// An offscreen RGBA8 target, drawn into and then copied back to the CPU.
    pub fn create_target(&self, width: u32, height: u32) -> (wgpu::Texture, wgpu::TextureView) {
        let texture = self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("carbine target"),
            size: wgpu::Extent3d {
                width: width.max(1),
                height: height.max(1),
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8Unorm,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
        });
        let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
        (texture, view)
    }

    /// The depth buffer that lets the world pass decide what is in front. The UI
    /// overlay never reads or writes it, which is why widgets stay on top.
    pub fn create_depth(&self, width: u32, height: u32) -> (wgpu::Texture, wgpu::TextureView) {
        let texture = self.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("carbine depth"),
            size: wgpu::Extent3d {
                width: width.max(1),
                height: height.max(1),
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: DEPTH_FORMAT,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT,
            view_formats: &[],
        });
        let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
        (texture, view)
    }

    /// The cast at the size the light's rung asks for. Moving a rung up or down is
    /// the only time this costs anything, and moving down hands the bigger map back.
    fn ensure_cast(&mut self, size: u32) {
        if self.cast.0 == size {
            return;
        }
        self.cast = make_cast(&self.device, size);
    }

    /// The buffer a frame's lamps are uploaded into, made once and kept: the register
    /// is as wide in an empty frame as in a full one.
    fn ensure_lamps(&mut self) -> wgpu::Buffer {
        self.lamp_register
            .get_or_insert_with(|| {
                self.device.create_buffer(&wgpu::BufferDescriptor {
                    label: Some("carbine lamps"),
                    size: std::mem::size_of::<Lights>() as u64,
                    usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
                    mapped_at_creation: false,
                })
            })
            .clone()
    }

    /// Records the scene and submits it, returning the submission index so the
    /// caller can present the texture it rendered into. `extent` is the target in
    /// pixels: the world is measured against its aspect ratio, UI against its size.
    pub fn draw(
        &mut self,
        view: &wgpu::TextureView,
        depth: &wgpu::TextureView,
        format: wgpu::TextureFormat,
        extent: (u32, u32),
        scene: &Scene,
    ) -> Result<wgpu::SubmissionIndex, RenderError> {
        let camera = scene.camera();
        let sky = scene.sky();
        let haze = scene.haze();
        let light = scene.light();
        // What the sun throws, and the nearest handful of lamps. Both are the same
        // for every object in the frame, so the register is filled once and bound to
        // all of them.
        let sunlight = scene.sunlight();
        let lamps = Lights::of(&scene.lamps(camera.position));
        let lamp_register = self.ensure_lamps();
        self.queue
            .write_buffer(&lamp_register, 0, bytemuck::bytes_of(&lamps));
        let aspect = extent.0 as f32 / extent.1.max(1) as f32;
        let view_proj = camera.view_projection(aspect);

        // The sun's own picture of the world is taken before anything is drawn into
        // the frame that reads it. A rung that casts nothing keeps its bindings
        // pointed at a texel wide map and a shader that never looks at it.
        let casting = light.shadows;
        let light_view = if casting {
            sun_view(sky.sun, camera.position, light.reach)
        } else {
            Mat4::IDENTITY
        };
        self.ensure_cast(if casting { light.shadow_map } else { BARE_CAST });
        let cast = self.cast.2.clone();

        // Solid objects first, then the translucent ones back to front, so each
        // blends over what the camera sees behind it.
        let mut opaque: Vec<DrawItem<'_>> = Vec::new();
        let mut glass: Vec<(f32, DrawItem<'_>)> = Vec::new();
        for item in scene.draw_items() {
            if item.alpha >= 1.0 {
                opaque.push(item);
            } else {
                glass.push((
                    (item.model.transform_point3(Vec3::ZERO) - camera.position).length(),
                    item,
                ));
            }
        }
        glass.sort_by(|(this, _), (other, _)| other.total_cmp(this));

        let skins: Vec<wgpu::TextureView> =
            opaque.iter().map(|item| self.item_skin(item)).collect();
        let glass_skins: Vec<wgpu::TextureView> =
            glass.iter().map(|(_, item)| self.item_skin(item)).collect();
        let ui_items = scene.ui_items();

        // A crowd is one instanced draw per skin, so the drops are put in image
        // order first and then back to front inside each run.
        let items = scene.particle_items();
        let mut crowd: Vec<(usize, f32)> = items
            .iter()
            .enumerate()
            .map(|(index, item)| (index, (item.at - camera.position).length()))
            .collect();
        crowd.sort_by(|(this, this_away), (other, other_away)| {
            items[*this]
                .texture
                .cmp(&items[*other].texture)
                .then(other_away.total_cmp(this_away))
        });
        let mut instances: Vec<ParticleInstance> = Vec::with_capacity(crowd.len());
        let mut runs: Vec<(Option<String>, wgpu::TextureView, u32, u32)> = Vec::new();
        for (index, _) in crowd {
            let item = &items[index];
            instances.push(ParticleInstance::of(item, camera.position));
            let skin_key = item.texture.map(str::to_owned);
            match runs.last_mut().filter(|run| run.0 == skin_key) {
                Some(run) => run.3 += 1,
                None => {
                    let skin = self.skin_for(item.texture, 0.0);
                    runs.push((skin_key, skin, instances.len() as u32 - 1, 1));
                }
            }
        }

        // Resolve the pictures before the text pipeline borrows the cache: a UI
        // item may be a plain shape, a packed skin or a live video frame.
        let ui_skins: Vec<wgpu::TextureView> = ui_items
            .iter()
            .map(|item| self.pick_skin(item.video, item.texture, item.fps))
            .collect();

        self.text_cache
            .prepare(&self.device, &self.queue, &ui_items);
        let text_pipeline =
            self.text_cache.atlas.as_ref().map(|_| {
                ensure_pipeline(&mut self.text, &self.device, format, &TEXT, ui_items.len())
            });
        let _world = ensure_pipeline(&mut self.world, &self.device, format, &WORLD, opaque.len());
        let glass_pipeline =
            ensure_pipeline(&mut self.glass, &self.device, format, &GLASS, glass.len());
        let sky_pipeline = if sky.enabled {
            Some(ensure_pipeline(
                &mut self.sky,
                &self.device,
                format,
                &SKY,
                1,
            ))
        } else {
            None
        };
        let particles_pipeline = if runs.is_empty() {
            None
        } else {
            // One set of uniforms serves the whole crowd: it is the same camera and
            // the same air, drop against drop.
            Some(ensure_pipeline(
                &mut self.particles,
                &self.device,
                format,
                &PARTICLES,
                1,
            ))
        };
        let ui_pipeline = if ui_items.is_empty() {
            None
        } else {
            Some(ensure_pipeline(
                &mut self.ui,
                &self.device,
                format,
                &UI,
                ui_items.len(),
            ))
        };

        let mut encoder = self
            .device
            .create_command_encoder(&wgpu::CommandEncoderDescriptor {
                label: Some("carbine frame"),
            });

        // The sun takes its picture of the world before anything is drawn into the
        // frame that reads it, so a shade is always this frame's and never the one
        // before it.
        if casting {
            let pipeline =
                ensure_pipeline(&mut self.casts, &self.device, format, &CAST, opaque.len());
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("carbine cast"),
                // Only depth is written: the cast is a picture of where the surface
                // of the world is, not of what color it is.
                color_attachments: &[],
                depth_stencil_attachment: Some(wgpu::RenderPassDepthStencilAttachment {
                    view: &cast,
                    depth_ops: Some(wgpu::Operations {
                        load: wgpu::LoadOp::Clear(1.0),
                        store: wgpu::StoreOp::Store,
                    }),
                    stencil_ops: None,
                }),
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            pass.set_pipeline(&pipeline.pipeline);
            for (index, item) in opaque.iter().enumerate() {
                let mesh = ensure_mesh(&mut self.meshes, &self.device, item.handle, item.mesh);
                let uniforms = CastUniforms {
                    light_view: light_view.to_cols_array_2d(),
                    model: item.model.to_cols_array_2d(),
                };
                self.queue.write_buffer(
                    &pipeline.uniforms[index],
                    0,
                    bytemuck::bytes_of(&uniforms),
                );
                let bind = bind_group(
                    &self.device,
                    &pipeline.layout,
                    &pipeline.uniforms[index],
                    &self.sampler,
                    &self.plain,
                    pipeline.skinned,
                    None,
                    None,
                    None,
                );
                pass.set_bind_group(0, &bind, &[]);
                pass.set_vertex_buffer(0, mesh.vertex.slice(..));
                pass.set_index_buffer(mesh.index.slice(..), wgpu::IndexFormat::Uint32);
                pass.draw_indexed(0..mesh.index_count, 0, 0..1);
            }
        }

        {
            let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("carbine frame"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations {
                        load: wgpu::LoadOp::Clear(CLEAR),
                        store: wgpu::StoreOp::Store,
                    },
                })],
                depth_stencil_attachment: Some(wgpu::RenderPassDepthStencilAttachment {
                    view: depth,
                    depth_ops: Some(wgpu::Operations {
                        load: wgpu::LoadOp::Clear(1.0),
                        store: wgpu::StoreOp::Store,
                    }),
                    stencil_ops: None,
                }),
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });

            if let Some(pipeline) = sky_pipeline {
                let uniforms = sky_uniforms(&view_proj, &sky, extent);
                self.queue
                    .write_buffer(&pipeline.uniforms[0], 0, bytemuck::bytes_of(&uniforms));
                let bind = bind_group(
                    &self.device,
                    &pipeline.layout,
                    &pipeline.uniforms[0],
                    &self.sampler,
                    &self.plain,
                    pipeline.skinned,
                    None,
                    None,
                    None,
                );
                pass.set_pipeline(&pipeline.pipeline);
                pass.set_bind_group(0, &bind, &[]);
                pass.draw(0..3, 0..1);
            }

            // One instanced draw per mesh+skin, rather than one draw per object.
            let instanced = ensure_pipeline(
                &mut self.world_instanced,
                &self.device,
                format,
                &WORLD_INSTANCED,
                opaque.len(),
            );
            // (mesh, skin) key, the copies' transforms and tints, the skin view,
            // and one original item whose shared uniforms are used.
            type DrawGroup = (
                (u64, Option<String>),
                Vec<InstanceRow>,
                wgpu::TextureView,
                usize,
            );
            let mut groups: Vec<DrawGroup> = Vec::new();
            for (index, item) in opaque.iter().enumerate() {
                let key = (item.handle.0, item.texture.map(str::to_owned));
                if let Some(group) = groups.iter_mut().find(|group| group.0 == key) {
                    group.1.push(InstanceRow {
                        model: item.model.to_cols_array_2d(),
                        tint: [item.color[0], item.color[1], item.color[2], item.alpha],
                    });
                } else {
                    groups.push((
                        key,
                        vec![InstanceRow {
                            model: item.model.to_cols_array_2d(),
                            tint: [item.color[0], item.color[1], item.color[2], item.alpha],
                        }],
                        skins[index].clone(),
                        index,
                    ));
                }
            }
            pass.set_pipeline(&instanced.pipeline);
            for (group_index, (_, rows, skin, example)) in groups.iter().enumerate() {
                let item = &opaque[*example];
                let mesh = ensure_mesh(&mut self.meshes, &self.device, item.handle, item.mesh);
                let mut uniforms = world_uniforms(
                    &view_proj,
                    item,
                    &sky,
                    &haze,
                    camera.position,
                    &light,
                    &light_view,
                    &sunlight,
                );
                uniforms.model = Mat4::IDENTITY.to_cols_array_2d();
                self.queue.write_buffer(
                    &instanced.uniforms[group_index],
                    0,
                    bytemuck::bytes_of(&uniforms),
                );
                let bind = bind_group(
                    &self.device,
                    &instanced.layout,
                    &instanced.uniforms[group_index],
                    &self.sampler,
                    skin,
                    instanced.skinned,
                    Some((&cast, &self.cast_sampler)),
                    Some(&lamp_register),
                    Some(&self.tile_sampler),
                );
                let instance_buffer =
                    self.device
                        .create_buffer_init(&wgpu::util::BufferInitDescriptor {
                            label: Some("carbine instances"),
                            contents: bytemuck::cast_slice(rows),
                            usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::STORAGE,
                        });
                let instance_bind = self.device.create_bind_group(&wgpu::BindGroupDescriptor {
                    label: Some("carbine instances"),
                    layout: instanced
                        .layout2
                        .as_ref()
                        .expect("an instanced pipeline has a second layout"),
                    entries: &[wgpu::BindGroupEntry {
                        binding: 0,
                        resource: instance_buffer.as_entire_binding(),
                    }],
                });
                pass.set_bind_group(0, &bind, &[]);
                pass.set_bind_group(1, &instance_bind, &[]);
                pass.set_vertex_buffer(0, mesh.vertex.slice(..));
                pass.set_vertex_buffer(1, instance_buffer.slice(..));
                pass.set_index_buffer(mesh.index.slice(..), wgpu::IndexFormat::Uint32);
                pass.draw_indexed(0..mesh.index_count, 0, 0..rows.len() as u32);
            }

            for (index, (_, item)) in glass.iter().enumerate() {
                let mesh = ensure_mesh(&mut self.meshes, &self.device, item.handle, item.mesh);
                let uniforms = world_uniforms(
                    &view_proj,
                    item,
                    &sky,
                    &haze,
                    camera.position,
                    &light,
                    &light_view,
                    &sunlight,
                );
                self.queue.write_buffer(
                    &glass_pipeline.uniforms[index],
                    0,
                    bytemuck::bytes_of(&uniforms),
                );
                let bind = bind_group(
                    &self.device,
                    &glass_pipeline.layout,
                    &glass_pipeline.uniforms[index],
                    &self.sampler,
                    &glass_skins[index],
                    glass_pipeline.skinned,
                    Some((&cast, &self.cast_sampler)),
                    Some(&lamp_register),
                    Some(&self.tile_sampler),
                );
                pass.set_pipeline(&glass_pipeline.pipeline);
                pass.set_bind_group(0, &bind, &[]);
                pass.set_vertex_buffer(0, mesh.vertex.slice(..));
                pass.set_index_buffer(mesh.index.slice(..), wgpu::IndexFormat::Uint32);
                pass.draw_indexed(0..mesh.index_count, 0, 0..1);
            }

            // The crowd is real geometry, so it is tested against the depth the
            // world wrote: a wall hides the rain behind it and a floor is where it
            // lands. It goes over the glass it falls past and under the interface.
            if let Some(pipeline) = particles_pipeline {
                let view_matrix = camera.view();
                let right = view_matrix.row(0).truncate();
                let up = view_matrix.row(1).truncate();
                let uniforms = ParticleUniforms {
                    view_proj: view_proj.to_cols_array_2d(),
                    right: [right.x, right.y, right.z, 0.0],
                    up: [up.x, up.y, up.z, 0.0],
                    fog: haze,
                    eyes: [camera.position.x, camera.position.y, camera.position.z, 0.0],
                };
                self.queue
                    .write_buffer(&pipeline.uniforms[0], 0, bytemuck::bytes_of(&uniforms));
                let buffer = ensure_crowd(
                    &mut self.crowd,
                    &self.device,
                    &self.queue,
                    bytemuck::cast_slice(&instances),
                );
                let crowd_bytes =
                    (instances.len() * std::mem::size_of::<ParticleInstance>()) as u64;

                pass.set_pipeline(&pipeline.pipeline);
                pass.set_vertex_buffer(0, self.quad.vertex.slice(..));
                pass.set_vertex_buffer(1, buffer.slice(0..crowd_bytes));
                pass.set_index_buffer(self.quad.index.slice(..), wgpu::IndexFormat::Uint32);
                for (_, skin, first, count) in &runs {
                    let bind = bind_group(
                        &self.device,
                        &pipeline.layout,
                        &pipeline.uniforms[0],
                        &self.sampler,
                        skin,
                        pipeline.skinned,
                        None,
                        None,
                        None,
                    );
                    pass.set_bind_group(0, &bind, &[]);
                    pass.draw_indexed(0..self.quad.index_count, 0, *first..*first + *count);
                }
            }
        }

        if let Some(pipeline) = ui_pipeline {
            let ui_proj = scene.ui_projection(extent.0, extent.1);

            {
                let mut pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                    label: Some("carbine ui"),
                    color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                        view,
                        depth_slice: None,
                        resolve_target: None,
                        ops: wgpu::Operations {
                            load: wgpu::LoadOp::Load,
                            store: wgpu::StoreOp::Store,
                        },
                    })],
                    depth_stencil_attachment: None,
                    timestamp_writes: None,
                    occlusion_query_set: None,
                    multiview_mask: None,
                });
                for (index, item) in ui_items.iter().enumerate() {
                    if let Some(text) = item.text {
                        let Some(mesh) = self.text_cache.mesh(item.node) else {
                            continue;
                        };
                        let pipeline = text_pipeline.as_ref().unwrap();
                        let scale = text.font_size / crate::text::FONT_SIZE;
                        let range = crate::text::SDF_RANGE * scale;
                        let uniforms = TextUniforms {
                            view_proj: ui_proj.to_cols_array_2d(),
                            model: item.model.to_cols_array_2d(),
                            color: item.color,
                            outline_color: text.outline_color.extend(1.0).to_array(),
                            distance: [
                                2.0 * range,
                                if text.outline {
                                    // Stay within the atlas's measured distance, not its rectangular padding.
                                    text.outline_width.min(range * 0.9)
                                } else {
                                    0.0
                                },
                                0.0,
                                0.0,
                            ],
                        };
                        self.queue.write_buffer(
                            &pipeline.uniforms[index],
                            0,
                            bytemuck::bytes_of(&uniforms),
                        );
                        let bind = bind_group(
                            &self.device,
                            &pipeline.layout,
                            &pipeline.uniforms[index],
                            &self.sampler,
                            self.text_cache.atlas.as_ref().unwrap(),
                            true,
                            None,
                            None,
                            None,
                        );
                        pass.set_pipeline(&pipeline.pipeline);
                        pass.set_bind_group(0, &bind, &[]);
                        pass.set_vertex_buffer(0, mesh.vertex.slice(..));
                        pass.set_index_buffer(mesh.index.slice(..), wgpu::IndexFormat::Uint32);
                        pass.draw_indexed(0..mesh.index_count, 0, 0..1);
                        continue;
                    }
                    pass.set_pipeline(&pipeline.pipeline);
                    let mesh = ensure_mesh(&mut self.meshes, &self.device, item.handle, item.mesh);
                    let uniforms = UiUniforms {
                        view_proj: ui_proj.to_cols_array_2d(),
                        model: item.model.to_cols_array_2d(),
                        color: item.color,
                        size: item.size,
                        corner: item.corner,
                        sides: item.sides,
                        outline: item.outline,
                        _pad: [0.0; 3],
                    };
                    self.queue.write_buffer(
                        &pipeline.uniforms[index],
                        0,
                        bytemuck::bytes_of(&uniforms),
                    );
                    let skin = ui_skins[index].clone();
                    let bind = bind_group(
                        &self.device,
                        &pipeline.layout,
                        &pipeline.uniforms[index],
                        &self.sampler,
                        &skin,
                        pipeline.skinned,
                        None,
                        None,
                        None,
                    );
                    pass.set_bind_group(0, &bind, &[]);
                    pass.set_vertex_buffer(0, mesh.vertex.slice(..));
                    pass.set_index_buffer(mesh.index.slice(..), wgpu::IndexFormat::Uint32);
                    pass.draw_indexed(0..mesh.index_count, 0, 0..1);
                }
            }
        }

        Ok(self.queue.submit([encoder.finish()]))
    }

    /// Uploads one video frame for a node, recreating the texture when the film's
    /// size changes. Rows are padded to the copy alignment wgpu asks for.
    pub fn upload_video(&mut self, id: u64, width: u32, height: u32, rgba: &[u8]) {
        if width == 0 || height == 0 || rgba.len() != (width as usize * height as usize * 4) {
            return;
        }
        let recreate = self
            .videos
            .get(&id)
            .is_none_or(|frame| frame.width != width || frame.height != height);
        if recreate {
            let texture = self.device.create_texture(&wgpu::TextureDescriptor {
                label: Some("carbine video frame"),
                size: wgpu::Extent3d {
                    width,
                    height,
                    depth_or_array_layers: 1,
                },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format: wgpu::TextureFormat::Rgba8Unorm,
                usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
                view_formats: &[],
            });
            let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
            self.videos.insert(
                id,
                VideoTexture {
                    _texture: texture,
                    view,
                    width,
                    height,
                },
            );
        }

        let row = width as usize * 4;
        let padded = row.next_multiple_of(256);
        let bytes: Vec<u8> = if padded == row {
            rgba.to_vec()
        } else {
            let mut padded_bytes = vec![0u8; padded * height as usize];
            for line in 0..height as usize {
                padded_bytes[line * padded..line * padded + row]
                    .copy_from_slice(&rgba[line * row..(line + 1) * row]);
            }
            padded_bytes
        };

        if let Some(frame) = self.videos.get(&id) {
            self.queue.write_texture(
                wgpu::TexelCopyTextureInfo {
                    texture: &frame._texture,
                    mip_level: 0,
                    origin: wgpu::Origin3d::ZERO,
                    aspect: wgpu::TextureAspect::All,
                },
                &bytes,
                wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(padded as u32),
                    rows_per_image: Some(height),
                },
                wgpu::Extent3d {
                    width,
                    height,
                    depth_or_array_layers: 1,
                },
            );
        }
    }

    fn video_for(&self, id: u64) -> Option<wgpu::TextureView> {
        self.videos.get(&id).map(|frame| frame.view.clone())
    }

    fn pick_skin(
        &mut self,
        video: Option<u64>,
        texture: Option<&str>,
        fps: f32,
    ) -> wgpu::TextureView {
        if let Some(id) = video
            && let Some(view) = self.video_for(id)
        {
            return view;
        }
        self.skin_for(texture, fps)
    }

    fn item_skin(&mut self, item: &carbine_core::DrawItem<'_>) -> wgpu::TextureView {
        self.pick_skin(item.video, item.texture, item.fps)
    }

    /// The skin for a path, reading and uploading it the first time it is asked
    /// for. A layered file animates from its own frames; a script may write a frame
    /// rate over that rate. A broken file leaves the object in its own color; the
    /// core is what tells the script about it.
    fn skin_for(&mut self, path: Option<&str>, fps: f32) -> wgpu::TextureView {
        let Some(path) = path else {
            return self.plain.clone();
        };
        if !self.skins.contains_key(path) {
            let skin = std::fs::read(path).ok().and_then(|bytes| {
                let texture = carbine_ktx::read(&bytes).ok()?;
                if texture.frame_count() > 1 {
                    let first = texture.frame(0)?.levels().first()?.bytes;
                    let (gpu, view) = upload_bc7(
                        &self.device,
                        &self.queue,
                        "carbine flipbook",
                        texture.width(),
                        texture.height(),
                        first,
                    );
                    let frames = (0..texture.frame_count())
                        .filter_map(|index| {
                            texture
                                .frame(index)?
                                .levels()
                                .first()
                                .map(|level| level.bytes.to_vec())
                        })
                        .collect();
                    Some(Skin {
                        view,
                        animation: Some(Animation {
                            texture: gpu,
                            frames,
                            width: texture.width(),
                            height: texture.height(),
                            fps: texture.fps().unwrap_or(8.0).max(0.1),
                            started: std::time::Instant::now(),
                            showing: 0,
                        }),
                    })
                } else {
                    Some(Skin {
                        view: upload_packed(&self.device, &self.queue, "carbine skin", &texture),
                        animation: None,
                    })
                }
            });
            self.skins.insert(path.to_owned(), skin);
        }
        let Some(skin) = self.skins.get_mut(path).and_then(|entry| entry.as_mut()) else {
            return self.plain.clone();
        };
        let Some(animation) = skin.animation.as_mut() else {
            return skin.view.clone();
        };
        if animation.frames.len() > 1 {
            let rate = if fps > 0.0 { fps } else { animation.fps };
            let index = (animation.started.elapsed().as_secs_f32() * rate) as usize
                % animation.frames.len();
            if index != animation.showing {
                let bytes = &animation.frames[index];
                write_bc7_frame(
                    &self.queue,
                    &animation.texture,
                    animation.width,
                    animation.height,
                    bytes,
                );
                animation.showing = index;
            }
        }
        skin.view.clone()
    }

    pub fn present(&self, texture: wgpu::SurfaceTexture) {
        self.queue.present(texture);
    }

    /// Copies a render target into CPU memory as packed RGBA8, row by row.
    pub fn read_pixels(
        &mut self,
        texture: &wgpu::Texture,
        width: u32,
        height: u32,
    ) -> Result<Vec<u8>, RenderError> {
        let bytes_per_row = (width * 4).next_multiple_of(COPY_ROW_ALIGNMENT);
        let size = u64::from(bytes_per_row) * u64::from(height);
        let staging = self.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("carbine readback"),
            size,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });

        let mut encoder = self
            .device
            .create_command_encoder(&wgpu::CommandEncoderDescriptor {
                label: Some("carbine readback"),
            });
        encoder.copy_texture_to_buffer(
            wgpu::TexelCopyTextureInfo {
                texture,
                mip_level: 0,
                origin: wgpu::Origin3d::ZERO,
                aspect: wgpu::TextureAspect::All,
            },
            wgpu::TexelCopyBufferInfo {
                buffer: &staging,
                layout: wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(bytes_per_row),
                    rows_per_image: Some(height),
                },
            },
            wgpu::Extent3d {
                width,
                height,
                depth_or_array_layers: 1,
            },
        );
        let index = self.queue.submit([encoder.finish()]);

        let view = staging.slice(..);
        let (sender, receiver) = std::sync::mpsc::channel();
        view.map_async(wgpu::MapMode::Read, move |result| {
            let _ = sender.send(result);
        });
        self.device
            .poll(wgpu::PollType::Wait {
                submission_index: Some(index),
                timeout: None,
            })
            .map_err(|error| RenderError::Readback(error.to_string()))?;
        receiver
            .recv()
            .map_err(|_| RenderError::Readback("the map callback was dropped".into()))?
            .map_err(|error| RenderError::Readback(error.to_string()))?;

        let padded = view
            .get_mapped_range()
            .map_err(|error| RenderError::Readback(error.to_string()))?;
        let mut packed = vec![0u8; (width * height * 4) as usize];
        let run = (width * 4) as usize;
        for row in 0..height {
            let start = (row * bytes_per_row) as usize;
            let target = (row * width * 4) as usize..((row + 1) * width * 4) as usize;
            packed[target].copy_from_slice(&padded[start..start + run]);
        }
        drop(padded);
        staging.unmap();

        Ok(packed)
    }
}

fn sky_uniforms(view_proj: &Mat4, sky: &Sky, extent: (u32, u32)) -> SkyUniforms {
    SkyUniforms {
        inverse_view_proj: view_proj.inverse().to_cols_array_2d(),
        zenith: [sky.zenith.x, sky.zenith.y, sky.zenith.z, 1.0],
        horizon: [sky.horizon.x, sky.horizon.y, sky.horizon.z, 1.0],
        viewport: [extent.0.max(1) as f32, extent.1.max(1) as f32],
        noise: sky.noise,
        _pad: 0.0,
    }
}

/// A square depth texture the sun's own picture of the world is drawn into.
fn make_cast(device: &wgpu::Device, size: u32) -> (u32, wgpu::Texture, wgpu::TextureView) {
    let texture = device.create_texture(&wgpu::TextureDescriptor {
        label: Some("carbine cast"),
        size: wgpu::Extent3d {
            width: size,
            height: size,
            depth_or_array_layers: 1,
        },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: DEPTH_FORMAT,
        usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING,
        view_formats: &[],
    });
    let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
    (size, texture, view)
}

/// The world seen from the sun, squared onto the cast.
///
/// The picture is centered on the eyes, because a shade is only worth drawing where
/// someone is standing to see it: everything past the reach stays lit and casts
/// nothing, which is how a wide reach stays cheap. The eyes sit `reach` in from the
/// front of the box, so the whole thing falls between the near and far planes.
fn sun_view(sun: Vec3, eyes: Vec3, reach: f32) -> Mat4 {
    // A sun almost overhead has no world +z left to stand the picture up with.
    let up = if sun.z.abs() > 0.99 { Vec3::Y } else { Vec3::Z };
    let seen_from = eyes + sun * reach;
    let box_of_view = glam::camera::rh::proj::directx::orthographic(
        -reach,
        reach,
        -reach,
        reach,
        0.1,
        2.0 * reach,
    );
    box_of_view * glam::camera::rh::view::look_at_mat4(seen_from, eyes, up)
}

#[allow(clippy::too_many_arguments)]
fn world_uniforms(
    view_proj: &Mat4,
    item: &DrawItem,
    sky: &Sky,
    haze: &[f32; 4],
    eyes: Vec3,
    light: &Light,
    light_view: &Mat4,
    sunlight: &[f32; 3],
) -> Uniforms {
    let map = light.shadow_map.max(1) as f32;
    let taps = light.softness as f32;
    Uniforms {
        view_proj: view_proj.to_cols_array_2d(),
        model: item.model.to_cols_array_2d(),
        light_view: light_view.to_cols_array_2d(),
        zenith: [sky.zenith.x, sky.zenith.y, sky.zenith.z, 0.0],
        horizon: [sky.horizon.x, sky.horizon.y, sky.horizon.z, 0.0],
        color: [item.color[0], item.color[1], item.color[2], item.alpha],
        sun: [sky.sun.x, sky.sun.y, sky.sun.z, sky.ambient],
        fog: *haze,
        eyes: [eyes.x, eyes.y, eyes.z, 0.0],
        // A rung that casts nothing leaves the whole of this read as "no lookup":
        // no texel to spread over, no taps to take, and a depth never compared.
        //
        // The last is how far back the cast is read from, so a pixel does not shade
        // the face it stands on. Two texels of a map that holds the whole reach in
        // one unit of depth is two steps of it.
        casting: [1.0 / map, taps, taps, 2.0 / map],
        // The backdrop only lends light when there is a backdrop drawn to lend it.
        sheen: [
            light.gloss,
            f32::from(light.sky_fill && sky.enabled),
            0.0,
            0.0,
        ],
        // The sun node's own color and strength, which is one for one as long as it
        // is the sun the world was born with and nobody has written on it.
        tint: [sunlight[0], sunlight[1], sunlight[2], 0.0],
        skinned: f32::from(item.texture.is_some() || item.video.is_some()),
        blocky: f32::from(light.style == LightType::Blocky),
        // A face is measured in the object's own meters, so the shader needs the
        // shape's reach along each axis as well as the tile size a script asked for.
        tile: item.tiling,
        latlong: f32::from(item.mesh.latlong),
        extent: item.mesh.natural_extent().to_array(),
        video: f32::from(item.video.is_some()),
    }
}

/// Pipelines whose shader reads a skin also need the sampler and texture bound
/// beside the uniforms; a pipeline whose layout was deduced from a shader that
/// reads neither must not be given them.
///
/// The same goes for the cast, which only the world and glass shaders declare. It
/// is filled on a rung that casts nothing too, because a deduced layout asks for
/// every binding the shader mentions whether or not this frame reads it. The lamp
/// register is bound the same way: an empty one is a frame that adds nothing. The
/// wrapping sampler goes with them, since the world shader reads it whenever a face
/// is measured in more than one tile, and a drop is never asked to be.
#[allow(clippy::too_many_arguments)]
fn bind_group(
    device: &wgpu::Device,
    layout: &wgpu::BindGroupLayout,
    uniforms: &wgpu::Buffer,
    sampler: &wgpu::Sampler,
    skin: &wgpu::TextureView,
    skinned: bool,
    cast: Option<(&wgpu::TextureView, &wgpu::Sampler)>,
    lamps: Option<&wgpu::Buffer>,
    tiled: Option<&wgpu::Sampler>,
) -> wgpu::BindGroup {
    let mut entries = vec![wgpu::BindGroupEntry {
        binding: 0,
        resource: uniforms.as_entire_binding(),
    }];
    if skinned {
        entries.push(wgpu::BindGroupEntry {
            binding: 1,
            resource: wgpu::BindingResource::Sampler(sampler),
        });
        entries.push(wgpu::BindGroupEntry {
            binding: 2,
            resource: wgpu::BindingResource::TextureView(skin),
        });
    }
    if let Some((cast_map, cast_sampler)) = cast {
        entries.push(wgpu::BindGroupEntry {
            binding: 3,
            resource: wgpu::BindingResource::TextureView(cast_map),
        });
        entries.push(wgpu::BindGroupEntry {
            binding: 4,
            resource: wgpu::BindingResource::Sampler(cast_sampler),
        });
    }
    if let Some(lamps) = lamps {
        entries.push(wgpu::BindGroupEntry {
            binding: 5,
            resource: lamps.as_entire_binding(),
        });
    }
    if let Some(tiled) = tiled {
        entries.push(wgpu::BindGroupEntry {
            binding: 6,
            resource: wgpu::BindingResource::Sampler(tiled),
        });
    }
    device.create_bind_group(&wgpu::BindGroupDescriptor {
        label: Some("carbine object"),
        layout,
        entries: &entries,
    })
}

/// A pipeline for one surface format, with enough uniform slots for the frame.
fn ensure_pipeline<'a>(
    pipelines: &'a mut HashMap<wgpu::TextureFormat, Pipeline>,
    device: &wgpu::Device,
    format: wgpu::TextureFormat,
    spec: &Spec,
    draw_count: usize,
) -> &'a mut Pipeline {
    let pipeline = pipelines.entry(format).or_insert_with(|| {
        let source = if spec.world_instanced {
            instanced_world_shader()
        } else {
            spec.source
        };
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some(spec.label),
            source: wgpu::ShaderSource::Wgsl(source.into()),
        });
        // A cast writes depth and nothing else, so it is built with no fragment
        // stage at all rather than one that writes to no one.
        let color_target = [Some(wgpu::ColorTargetState {
            format,
            blend: Some(wgpu::BlendState::ALPHA_BLENDING),
            write_mask: wgpu::ColorWrites::ALL,
        })];
        let fragment = (!spec.depth_only).then(|| wgpu::FragmentState {
            module: &shader,
            entry_point: Some("fragment"),
            compilation_options: Default::default(),
            targets: &color_target,
        });
        let pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some(spec.label),
            layout: None,
            vertex: wgpu::VertexState {
                module: &shader,
                entry_point: Some("versus"),
                compilation_options: Default::default(),
                buffers: if spec.fullscreen {
                    &[]
                } else if spec.instanced {
                    &PARTICLE_LAYOUTS
                } else if spec.world_instanced {
                    &WORLD_INSTANCE_LAYOUTS
                } else {
                    &VERTEX_LAYOUTS
                },
            },
            primitive: wgpu::PrimitiveState {
                topology: wgpu::PrimitiveTopology::TriangleList,
                strip_index_format: None,
                front_face: wgpu::FrontFace::Ccw,
                // Flat shapes such as a floor tile are authored to be seen from
                // either side, so nothing is culled.
                cull_mode: None,
                unclipped_depth: false,
                polygon_mode: wgpu::PolygonMode::Fill,
                conservative: false,
            },
            depth_stencil: spec.depth.then(|| wgpu::DepthStencilState {
                format: DEPTH_FORMAT,
                depth_write_enabled: Some(spec.depth_write),
                // Only a solid object claims the depth it lands in; translucent
                // objects and the backdrop are tested but never written.
                depth_compare: Some(if spec.fullscreen {
                    wgpu::CompareFunction::Always
                } else {
                    wgpu::CompareFunction::Less
                }),
                stencil: wgpu::StencilState::default(),
                bias: wgpu::DepthBiasState::default(),
            }),
            multisample: wgpu::MultisampleState::default(),
            fragment,
            multiview_mask: None,
            cache: None,
        });
        let layout = pipeline.get_bind_group_layout(0);
        let layout2 = if spec.world_instanced {
            Some(pipeline.get_bind_group_layout(1))
        } else {
            None
        };
        Pipeline {
            pipeline,
            layout,
            layout2,
            uniform_bytes: spec.uniform_bytes as u64,
            uniforms: Vec::new(),
            skinned: spec.skinned,
        }
    });

    while pipeline.uniforms.len() < draw_count {
        pipeline
            .uniforms
            .push(device.create_buffer(&wgpu::BufferDescriptor {
                label: Some("carbine uniforms"),
                size: pipeline.uniform_bytes,
                usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
                mapped_at_creation: false,
            }));
    }

    pipeline
}

fn ensure_mesh<'a>(
    meshes: &'a mut HashMap<MeshHandle, GpuMesh>,
    device: &wgpu::Device,
    handle: MeshHandle,
    mesh: &MeshData,
) -> &'a GpuMesh {
    meshes.entry(handle).or_insert_with(|| {
        let vertices: Vec<Vertex> = mesh
            .positions
            .iter()
            .enumerate()
            .map(|(index, position)| Vertex {
                position: position.to_array(),
                normal: mesh.normals[index].to_array(),
                uv: mesh.uvs[index].to_array(),
            })
            .collect();
        let vertex = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("carbine vertices"),
            contents: bytemuck::cast_slice(&vertices),
            usage: wgpu::BufferUsages::VERTEX,
        });
        let index = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("carbine indices"),
            contents: bytemuck::cast_slice(&mesh.indices),
            usage: wgpu::BufferUsages::INDEX,
        });
        GpuMesh {
            vertex,
            index,
            index_count: mesh.indices.len() as u32,
        }
    })
}

/// A packed image goes onto the GPU as the bytes it already is: BC7 blocks, every
/// level of its mip chain, with no decoder between the file and video memory.
///
/// The chain's own transfer flag stays in the file. Carbine's pipeline is
/// display-referred — a color reaches the screen exactly as it is stored — so a
/// texel has to do the same, and an sRGB-decoded sample would darken every picture.
/// Create the single-mip BC7 texture a flipbook swaps frames into.
fn upload_bc7(
    device: &wgpu::Device,
    queue: &wgpu::Queue,
    label: &str,
    width: u32,
    height: u32,
    bytes: &[u8],
) -> (wgpu::Texture, wgpu::TextureView) {
    let texture = device.create_texture(&wgpu::TextureDescriptor {
        label: Some(label),
        size: wgpu::Extent3d {
            width,
            height,
            depth_or_array_layers: 1,
        },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::Bc7RgbaUnorm,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    write_bc7_frame(queue, &texture, width, height, bytes);
    let view = texture.create_view(&wgpu::TextureViewDescriptor::default());
    (texture, view)
}

/// Replace level zero of a flipbook with one frame's BC7 blocks.
fn write_bc7_frame(
    queue: &wgpu::Queue,
    texture: &wgpu::Texture,
    width: u32,
    height: u32,
    bytes: &[u8],
) {
    let columns = width.div_ceil(4);
    let rows = height.div_ceil(4);
    queue.write_texture(
        wgpu::TexelCopyTextureInfo {
            texture,
            mip_level: 0,
            origin: wgpu::Origin3d::ZERO,
            aspect: wgpu::TextureAspect::All,
        },
        bytes,
        wgpu::TexelCopyBufferLayout {
            offset: 0,
            bytes_per_row: Some(columns * 16),
            rows_per_image: Some(rows),
        },
        wgpu::Extent3d {
            width: columns * 4,
            height: rows * 4,
            depth_or_array_layers: 1,
        },
    );
}

fn upload_packed(
    device: &wgpu::Device,
    queue: &wgpu::Queue,
    label: &str,
    texture: &carbine_ktx::Texture<'_>,
) -> wgpu::TextureView {
    let gpu = device.create_texture(&wgpu::TextureDescriptor {
        label: Some(label),
        size: wgpu::Extent3d {
            width: texture.width(),
            height: texture.height(),
            depth_or_array_layers: 1,
        },
        mip_level_count: texture.levels().len() as u32,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::Bc7RgbaUnorm,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    for (level, blocks) in texture.levels().iter().enumerate() {
        // BC7 pads an edge that is not a whole block out to one, and the queue counts a
        // copy in whole blocks, so the size handed over is the padded one. The texels
        // past the picture live in blocks the sampler is never pointed at.
        let (rows, columns) = (blocks.height.div_ceil(4), blocks.width.div_ceil(4));
        queue.write_texture(
            wgpu::TexelCopyTextureInfo {
                texture: &gpu,
                mip_level: level as u32,
                origin: wgpu::Origin3d::ZERO,
                aspect: wgpu::TextureAspect::All,
            },
            blocks.bytes,
            wgpu::TexelCopyBufferLayout {
                offset: 0,
                bytes_per_row: Some(columns * 16),
                rows_per_image: Some(rows),
            },
            wgpu::Extent3d {
                width: columns * 4,
                height: rows * 4,
                depth_or_array_layers: 1,
            },
        );
    }
    gpu.create_view(&wgpu::TextureViewDescriptor::default())
}

/// One uncompressed RGBA8 picture, which is what the stand-in white pixel is.
fn upload_rgba(
    device: &wgpu::Device,
    queue: &wgpu::Queue,
    label: &str,
    width: u32,
    height: u32,
    bytes: &[u8],
) -> wgpu::TextureView {
    let texture = device.create_texture(&wgpu::TextureDescriptor {
        label: Some(label),
        size: wgpu::Extent3d {
            width: width.max(1),
            height: height.max(1),
            depth_or_array_layers: 1,
        },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::Rgba8Unorm,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    queue.write_texture(
        wgpu::TexelCopyTextureInfo {
            texture: &texture,
            mip_level: 0,
            origin: wgpu::Origin3d::ZERO,
            aspect: wgpu::TextureAspect::All,
        },
        bytes,
        wgpu::TexelCopyBufferLayout {
            offset: 0,
            bytes_per_row: Some(width.max(1) * 4),
            rows_per_image: Some(height.max(1)),
        },
        wgpu::Extent3d {
            width: width.max(1),
            height: height.max(1),
            depth_or_array_layers: 1,
        },
    );
    texture.create_view(&wgpu::TextureViewDescriptor::default())
}

const VERTEX_ATTRIBUTES: [wgpu::VertexAttribute; 3] =
    wgpu::vertex_attr_array![0 => Float32x3, 1 => Float32x3, 2 => Float32x2];

static VERTEX_LAYOUTS: [Option<wgpu::VertexBufferLayout<'static>>; 1] =
    [Some(wgpu::VertexBufferLayout {
        array_stride: std::mem::size_of::<Vertex>() as u64,
        step_mode: wgpu::VertexStepMode::Vertex,
        attributes: &VERTEX_ATTRIBUTES,
    })];

/// The four corners of a quad, in its own axes, and the two triangles cut from
/// them. Every drop in a crowd is this same square, stood up to face the eyes.
const QUAD_CORNERS: [[f32; 2]; 4] = [[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]];
const QUAD_INDICES: [u32; 6] = [0, 1, 2, 0, 2, 3];

const QUAD_ATTRIBUTES: [wgpu::VertexAttribute; 1] = wgpu::vertex_attr_array![0 => Float32x2];

const WORLD_INSTANCE_ATTRIBUTES: [wgpu::VertexAttribute; 5] = wgpu::vertex_attr_array![
    3 => Float32x4,
    4 => Float32x4,
    5 => Float32x4,
    6 => Float32x4,
    7 => Float32x4,
];

static WORLD_INSTANCE_LAYOUTS: [Option<wgpu::VertexBufferLayout<'static>>; 2] = [
    Some(wgpu::VertexBufferLayout {
        array_stride: std::mem::size_of::<Vertex>() as u64,
        step_mode: wgpu::VertexStepMode::Vertex,
        attributes: &VERTEX_ATTRIBUTES,
    }),
    Some(wgpu::VertexBufferLayout {
        array_stride: std::mem::size_of::<InstanceRow>() as u64,
        step_mode: wgpu::VertexStepMode::Instance,
        attributes: &WORLD_INSTANCE_ATTRIBUTES,
    }),
];

const INSTANCE_ATTRIBUTES: [wgpu::VertexAttribute; 4] =
    wgpu::vertex_attr_array![1 => Float32x4, 2 => Float32x4, 3 => Float32x4, 4 => Float32x4];

static PARTICLE_LAYOUTS: [Option<wgpu::VertexBufferLayout<'static>>; 2] = [
    Some(wgpu::VertexBufferLayout {
        array_stride: std::mem::size_of::<[f32; 2]>() as u64,
        step_mode: wgpu::VertexStepMode::Vertex,
        attributes: &QUAD_ATTRIBUTES,
    }),
    Some(wgpu::VertexBufferLayout {
        array_stride: std::mem::size_of::<ParticleInstance>() as u64,
        step_mode: wgpu::VertexStepMode::Instance,
        attributes: &INSTANCE_ATTRIBUTES,
    }),
];

/// The quad every instanced drop is cut from, made once per device.
fn unit_quad(device: &wgpu::Device) -> GpuMesh {
    let vertex = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("carbine crowd quad"),
        contents: bytemuck::cast_slice(&QUAD_CORNERS),
        usage: wgpu::BufferUsages::VERTEX,
    });
    let index = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("carbine crowd indices"),
        contents: bytemuck::cast_slice(&QUAD_INDICES),
        usage: wgpu::BufferUsages::INDEX,
    });
    GpuMesh {
        vertex,
        index,
        index_count: QUAD_INDICES.len() as u32,
    }
}

/// Uploads a frame's crowd, growing the instance buffer only when more things are
/// in the air than the last frame had room for.
fn ensure_crowd(
    crowd: &mut Option<wgpu::Buffer>,
    device: &wgpu::Device,
    queue: &wgpu::Queue,
    bytes: &[u8],
) -> wgpu::Buffer {
    let needed = bytes.len() as u64;
    let room = crowd.as_ref().map_or(0, |buffer| buffer.size());
    if room < needed {
        *crowd = Some(device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("carbine crowd"),
            size: needed,
            usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        }));
    }
    let buffer = crowd
        .as_ref()
        .expect("a crowd that was asked to be uploaded has no buffer");
    queue.write_buffer(buffer, 0, bytes);
    buffer.clone()
}

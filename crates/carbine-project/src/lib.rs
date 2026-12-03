//! A project on disk: one folder per object, geometry in `.glb`, audio in `.wav`
//! or `.mp3`, and everything else in plain RON.
//!
//! The engine tree is mirrored as a directory tree, so `ls` shows the world:
//!
//! ```text
//! MyWorld/
//!   project.ron
//!   World/
//!     object.ron
//!     Groundplane/
//!       object.ron
//!       geometry.glb
//!     Skyceiling/
//!       object.ron
//!     Crate/
//!       object.ron
//!       geometry.glb
//!     Music/
//!       object.ron
//!       audio.wav
//! ```
//!
//! A node that draws geometry writes it as a `.glb`; a sound writes its samples as
//! the audio file it already had. `object.ron` next to it carries the knobs the
//! engine needs that no model or audio container can hold.

use std::collections::HashSet;
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};

use carbine_core::{NodeId, Scene, Seed, TerrainQuality, VecField};
use glam::{Quat, Vec2, Vec3};
use serde::{Deserialize, Serialize};

#[derive(Debug)]
pub enum ProjectError {
    Io { path: String, why: String },
    Ron { path: String, why: String },
    Glb { path: String, why: String },
    Core(String),
}

impl fmt::Display for ProjectError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io { path, why } => {
                write!(formatter, "\"{path}\" could not be read or written: {why}")
            }
            Self::Ron { path, why } => {
                write!(formatter, "\"{path}\" is not valid project RON: {why}")
            }
            Self::Glb { path, why } => write!(
                formatter,
                "\"{path}\" is not a model Carbine can read: {why}"
            ),
            Self::Core(why) => write!(formatter, "the scene refused the project: {why}"),
        }
    }
}

impl std::error::Error for ProjectError {}

fn io(path: &Path, error: std::io::Error) -> ProjectError {
    ProjectError::Io {
        path: path.display().to_string(),
        why: error.to_string(),
    }
}

fn core(error: carbine_core::SceneError) -> ProjectError {
    ProjectError::Core(error.to_string())
}

/// The project file at the root. `roots` are folder names in save order.
#[derive(Serialize, Deserialize, Default)]
struct ProjectDoc {
    version: u32,
    roots: Vec<String>,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct NodeDoc {
    name: String,
    kind: String,
    ui: bool,
    children: Vec<String>,
    position: [f32; 3],
    rotation: [f32; 4],
    scale: [f32; 3],
    color: [f32; 3],
    opacity: f32,
    visible: bool,
    latlong: bool,
    anchored: bool,
    gravity: bool,
    gravity_pull: f32,
    mass: f32,
    collision: bool,
    collision_type: String,
    texture: Option<String>,
    texture_tiling: f32,
    model: Option<String>,
    terrain: Option<TerrainDoc>,
    sound: Option<SoundDoc>,
    video: Option<VideoDoc>,
    entity: Option<EntityDoc>,
    building: Option<BuildingDoc>,
    particles: Option<ParticlesDoc>,
    text: Option<TextDoc>,
    shape: Option<ShapeDoc>,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct TerrainDoc {
    size: [f32; 2],
    relief: f32,
    quality: String,
    seed: u64,
    biome: String,
    trees: usize,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct SoundDoc {
    source: Option<String>,
    volume: f32,
    looping: bool,
    spatial: bool,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct VideoDoc {
    source: Option<String>,
    volume: f32,
    looping: bool,
    spatial: bool,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct EntityDoc {
    health: f32,
    damage: f32,
    hit_pause: f32,
    stays_after_death: bool,
    has_body: bool,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct BuildingDoc {
    style: String,
    floors: usize,
    width: f32,
    depth: f32,
    seed: u64,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct ParticlesDoc {
    shape: String,
    count: usize,
    size: f32,
    speed: f32,
    direction: [f32; 3],
    area: [f32; 3],
    lifetime: f32,
    seed: u64,
    active: bool,
    collide: bool,
    splash: usize,
    recycle: bool,
    on_sky: bool,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct TextDoc {
    content: String,
    size: f32,
    word_wrap: bool,
    width: f32,
    outline: bool,
    outline_width: f32,
    outline_color: [f32; 3],
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct ShapeDoc {
    corner: f32,
    polygon: u32,
    outline: f32,
}

/// Saves a scene as a project directory, returning the directory.
pub fn save(scene: &Scene, directory: &Path) -> Result<PathBuf, ProjectError> {
    if directory.exists() {
        fs::remove_dir_all(directory).map_err(|error| io(directory, error))?;
    }
    fs::create_dir_all(directory).map_err(|error| io(directory, error))?;

    let mut roots = Vec::new();
    let sun = scene.sun();
    for id in scene.children(scene.root()).map_err(core)? {
        if Some(id) == sun || is_runtime_copy(scene, id) {
            continue;
        }
        let mut used = HashSet::new();
        roots.push(save_node(scene, id, directory, &mut used)?);
    }

    let doc = ProjectDoc { version: 1, roots };
    let text =
        ron::ser::to_string_pretty(&doc, ron::ser::PrettyConfig::default()).map_err(|why| {
            ProjectError::Ron {
                path: directory.join("project.ron").display().to_string(),
                why: why.to_string(),
            }
        })?;
    fs::write(directory.join("project.ron"), text).map_err(|error| io(directory, error))?;
    Ok(directory.to_path_buf())
}

/// A linked duplicate is a runtime instance, not an authored asset. Its group
/// head is the written node; the copies live only in memory.
fn is_runtime_copy(scene: &Scene, id: NodeId) -> bool {
    scene.is_linked(id).unwrap_or(false) && scene.link_head(id) != id
}

fn save_node(
    scene: &Scene,
    id: NodeId,
    parent_dir: &Path,
    used: &mut HashSet<String>,
) -> Result<String, ProjectError> {
    let name = scene.name(id).map_err(core)?.to_owned();
    let source_name = scene
        .model(id)
        .ok()
        .flatten()
        .and_then(|path| source_stem(&path))
        .or_else(|| {
            scene
                .sound_source(id)
                .ok()
                .flatten()
                .and_then(|path| source_stem(&path))
        })
        .or_else(|| {
            scene
                .video_source(id)
                .ok()
                .flatten()
                .and_then(|path| source_stem(&path))
        })
        .or_else(|| {
            scene
                .texture(id)
                .ok()
                .flatten()
                .and_then(|path| source_stem(&path))
        });
    let folder_name = unique_folder(source_name.as_deref().unwrap_or(&name), used);
    let folder = parent_dir.join(&folder_name);
    fs::create_dir_all(&folder).map_err(|error| io(&folder, error))?;

    let mut doc = NodeDoc {
        name: name.clone(),
        kind: scene.kind(id).map_err(core)?.to_owned(),
        ui: scene.is_ui(id).map_err(core)?,
        children: Vec::new(),
        position: scene
            .vec_field(id, VecField::Position)
            .map_err(core)?
            .to_array(),
        rotation: scene.rotation(id).map_err(core)?.to_array(),
        scale: scene
            .vec_field(id, VecField::Scale)
            .map_err(core)?
            .to_array(),
        color: scene.color(id).map_err(core)?.to_array(),
        opacity: scene.alpha(id).map_err(core)?,
        visible: scene.is_visible(id).map_err(core)?,
        latlong: scene.mesh(id).map(|mesh| mesh.latlong).unwrap_or(false),
        anchored: scene.is_anchored(id).map_err(core)?,
        gravity: scene.uses_gravity(id).map_err(core)?,
        gravity_pull: scene.gravity_pull(id).map_err(core)?,
        mass: scene.mass(id).map_err(core)?,
        collision: scene.has_collision(id).map_err(core)?,
        collision_type: "box".to_owned(),
        texture: None,
        texture_tiling: scene.tiling(id).map_err(core)?,
        model: None,
        terrain: None,
        sound: None,
        video: None,
        entity: None,
        building: None,
        particles: None,
        text: None,
        shape: None,
    };

    if doc.collision {
        doc.collision_type = scene.collision_type(id).map_err(core)?.name().to_owned();
    }

    if let Some(texture) = scene.texture(id).map_err(core)? {
        doc.texture = copy_asset(&texture, &folder, "texture");
    }

    if let Some(model) = scene.model(id).map_err(core)? {
        doc.model = copy_asset(&model, &folder, "model");
    } else if let Ok(mesh) = scene.mesh(id) {
        write_geometry(&folder, &mesh)?;
    }

    if scene.is_terrain(id).map_err(core)? {
        let field = TerrainDoc {
            size: scene.terrain_size(id).map_err(core)?.to_array(),
            relief: scene.terrain_relief(id).map_err(core)?,
            quality: scene.terrain_quality(id).map_err(core)?.name().to_owned(),
            seed: scene.terrain_seed(id).map_err(core)?,
            biome: scene.terrain_biome(id).map_err(core)?.name().to_owned(),
            trees: scene.terrain_tree_count(id).map_err(core)?,
        };
        doc.terrain = Some(field);
    } else if scene.is_sound(id).map_err(core)? {
        let source = scene.sound_source(id).map_err(core)?;
        doc.sound = Some(SoundDoc {
            source: source
                .as_deref()
                .and_then(|path| copy_asset(path, &folder, "audio")),
            volume: scene.sound_volume(id).map_err(core)?,
            looping: scene.sound_looping(id).map_err(core)?,
            spatial: scene.sound_spatial(id).map_err(core)?,
        });
    } else if scene.is_video(id).map_err(core)? {
        let source = scene.video_source(id).map_err(core)?;
        doc.video = Some(VideoDoc {
            source: source
                .as_deref()
                .and_then(|path| copy_asset(path, &folder, "video")),
            volume: scene.video_volume(id).map_err(core)?,
            looping: scene.video_looping(id).map_err(core)?,
            spatial: scene.video_spatial(id).map_err(core)?,
        });
    } else if scene.is_entity(id).map_err(core)? {
        doc.entity = Some(EntityDoc {
            health: scene.health(id).map_err(core)?,
            damage: scene.damage(id).map_err(core)?,
            hit_pause: scene.hit_pause(id).map_err(core)?,
            stays_after_death: scene.stays_after_death(id).map_err(core)?,
            has_body: scene.has_body(id).map_err(core)?,
        });
    } else if scene.is_building(id).map_err(core)? {
        let shape = scene.building_dimensions(id).map_err(core)?;
        doc.building = Some(BuildingDoc {
            style: scene.building_style(id).map_err(core)?.name().to_owned(),
            floors: scene.building_floors(id).map_err(core)?,
            width: shape.x,
            depth: shape.y,
            seed: scene.building_seed(id).map_err(core)?.0,
        });
    } else if scene.is_particle_system(id).map_err(core)? {
        doc.particles = Some(ParticlesDoc {
            shape: scene.particle_shape(id).map_err(core)?.name().to_owned(),
            count: scene.particle_count(id).map_err(core)?,
            size: scene.particle_size(id).map_err(core)?,
            speed: scene.particle_speed(id).map_err(core)?,
            direction: scene.particle_direction(id).map_err(core)?.to_array(),
            area: scene.particle_area(id).map_err(core)?.to_array(),
            lifetime: scene.particle_lifetime(id).map_err(core)?,
            seed: scene.particle_seed(id).map_err(core)?,
            active: scene.particles_are_active(id).map_err(core)?,
            collide: scene.particles_collide(id).map_err(core)?,
            splash: scene.particle_splash(id).map_err(core)?,
            recycle: scene.particles_recycle(id).map_err(core)?,
            on_sky: scene.particles_on_sky(id).map_err(core)?,
        });
    } else if scene.is_text(id).map_err(core)? {
        doc.text = Some(TextDoc {
            content: scene.text_content(id).map_err(core)?.to_owned(),
            size: scene.text_size(id).map_err(core)?,
            word_wrap: scene.text_word_wrap(id).map_err(core)?,
            width: scene.text_width(id).map_err(core)?,
            outline: scene.text_outline(id).map_err(core)?,
            outline_width: scene.text_outline_width(id).map_err(core)?,
            outline_color: scene.text_outline_color(id).map_err(core)?.to_array(),
        });
    } else if scene.is_ui(id).map_err(core)? {
        doc.shape = Some(ShapeDoc {
            corner: scene.corner(id).map_err(core)?,
            polygon: scene.polygon_sides(id).map_err(core)?,
            outline: scene.outline(id).map_err(core)?,
        });
    }

    if doc.model.is_none() && doc.terrain.is_none() {
        let mut used = HashSet::new();
        for child in scene.children(id).map_err(core)? {
            if Some(child) == scene.sun() || is_runtime_copy(scene, child) {
                continue;
            }
            doc.children
                .push(save_node(scene, child, &folder, &mut used)?);
        }
    }

    let text =
        ron::ser::to_string_pretty(&doc, ron::ser::PrettyConfig::default()).map_err(|why| {
            ProjectError::Ron {
                path: folder.join("object.ron").display().to_string(),
                why: why.to_string(),
            }
        })?;
    fs::write(folder.join("object.ron"), text).map_err(|error| io(&folder, error))?;
    Ok(folder_name)
}

fn write_geometry(folder: &Path, mesh: &carbine_core::MeshData) -> Result<(), ProjectError> {
    let part = carbine_glb::Part {
        positions: mesh.positions.clone(),
        normals: mesh.normals.clone(),
        uvs: mesh.uvs.clone(),
        indices: mesh.indices.clone(),
        material: carbine_glb::Material::DEFAULT,
    };
    let model = carbine_glb::Model::new(
        vec![carbine_glb::Node {
            name: Some("geometry".to_owned()),
            transform: carbine_glb::Transform::IDENTITY,
            children: Vec::new(),
            parts: vec![part],
        }],
        vec![0],
    );
    let bytes = carbine_glb::write(&model);
    let path = folder.join("geometry.glb");
    fs::write(&path, bytes).map_err(|error| io(&path, error))
}

fn copy_asset(source: &str, folder: &Path, stem: &str) -> Option<String> {
    let source = Path::new(source);
    if !source.is_file() {
        return None;
    }
    let extension = source
        .extension()
        .and_then(|ext| ext.to_str())
        .unwrap_or("bin")
        .to_ascii_lowercase();
    let name = format!("{stem}.{extension}");
    let target = folder.join(&name);
    fs::copy(source, &target).ok()?;
    Some(name)
}

/// A node that wears a file is named after that file on disk, not after the
/// script handle. A generated body with no source keeps its own name.
fn source_stem(path: &str) -> Option<String> {
    Path::new(path)
        .file_stem()
        .and_then(|stem| stem.to_str())
        .map(str::to_owned)
}

fn unique_folder(name: &str, used: &mut HashSet<String>) -> String {
    let mut base: String = name
        .chars()
        .map(|ch| {
            if ch.is_ascii_alphanumeric() || ch == '-' || ch == '_' {
                ch
            } else {
                '_'
            }
        })
        .collect();
    base = base.trim_matches('_').to_owned();
    if base.is_empty() {
        base = "Node".to_owned();
    }
    let mut candidate = base.clone();
    let mut index = 2;
    while !used.insert(candidate.clone()) {
        candidate = format!("{base}-{index}");
        index += 1;
    }
    candidate
}

/// Loads a project directory into the scene, replacing authored content.
pub fn load(scene: &mut Scene, directory: &Path) -> Result<(), ProjectError> {
    let project_path = directory.join("project.ron");
    let text = fs::read_to_string(&project_path).map_err(|error| io(&project_path, error))?;
    let project: ProjectDoc = ron::from_str(&text).map_err(|why| ProjectError::Ron {
        path: project_path.display().to_string(),
        why: why.to_string(),
    })?;
    scene.clear();
    for root in project.roots {
        load_node(scene, directory, &root, None)?;
    }
    Ok(())
}

fn load_node(
    scene: &mut Scene,
    parent_dir: &Path,
    folder_name: &str,
    parent: Option<NodeId>,
) -> Result<NodeId, ProjectError> {
    let folder = parent_dir.join(folder_name);
    let object_path = folder.join("object.ron");
    let text = fs::read_to_string(&object_path).map_err(|error| io(&object_path, error))?;
    let doc: NodeDoc = ron::from_str(&text).map_err(|why| ProjectError::Ron {
        path: object_path.display().to_string(),
        why: why.to_string(),
    })?;

    let id = create_node(scene, &doc, &folder, parent)?;
    apply_common(scene, id, &doc, &folder)?;

    for child in &doc.children {
        load_node(scene, &folder, child, Some(id))?;
    }
    Ok(id)
}

fn create_node(
    scene: &mut Scene,
    doc: &NodeDoc,
    _folder: &Path,
    parent: Option<NodeId>,
) -> Result<NodeId, ProjectError> {
    let name = Some(doc.name.clone());
    if let Some(entity) = &doc.entity {
        return scene
            .spawn_entity(
                if entity.has_body {
                    Some(&doc.kind)
                } else {
                    None
                },
                name,
                parent,
                None,
                entity.health,
                entity.damage,
            )
            .map_err(core);
    }
    if doc.ui {
        return scene.create_ui(&doc.kind, name, parent).map_err(core);
    }
    match doc.kind.as_str() {
        "world" | "building" => {
            return scene
                .create_container(&doc.kind, name, parent)
                .map_err(core);
        }
        "particles" => return scene.create_particles(name, parent).map_err(core),
        "terrain" => {
            let field = doc.terrain.as_ref();
            return scene
                .create_terrain_full(
                    name,
                    parent,
                    Vec2::from_array(field.map(|f| f.size).unwrap_or([64.0, 64.0])),
                    field.map(|f| f.relief).unwrap_or(6.0),
                    field
                        .and_then(|f| TerrainQuality::from_name(&f.quality))
                        .unwrap_or_default(),
                    Seed(field.map(|f| f.seed).unwrap_or(Seed::default().0)),
                    field
                        .and_then(|f| carbine_core::Biome::from_name(&f.biome))
                        .unwrap_or_default(),
                    field.map(|f| f.trees).unwrap_or(0),
                )
                .map_err(core);
        }
        _ => {}
    }
    if let Ok(id) = scene.create(&doc.kind, name.clone(), parent) {
        return Ok(id);
    }
    scene
        .create_container(&doc.kind, name, parent)
        .map_err(core)
}

fn apply_common(
    scene: &mut Scene,
    id: NodeId,
    doc: &NodeDoc,
    folder: &Path,
) -> Result<(), ProjectError> {
    scene
        .set_vec_field(id, VecField::Position, Vec3::from_array(doc.position))
        .map_err(core)?;
    scene
        .set_vec_field(id, VecField::Scale, Vec3::from_array(doc.scale))
        .map_err(core)?;
    scene
        .set_rotation(id, Quat::from_array(doc.rotation))
        .map_err(core)?;
    scene
        .set_color(id, Vec3::from_array(doc.color))
        .map_err(core)?;
    scene.set_alpha(id, doc.opacity).map_err(core)?;
    scene.set_visible(id, doc.visible).map_err(core)?;
    scene.set_anchored(id, doc.anchored).map_err(core)?;
    scene.set_uses_gravity(id, doc.gravity).map_err(core)?;
    scene.set_gravity_pull(id, doc.gravity_pull).map_err(core)?;
    scene.set_mass(id, doc.mass).map_err(core)?;
    if doc.collision {
        scene.set_collision(id, true).map_err(core)?;
        let _ = scene.set_collision_type_name(id, &doc.collision_type);
    }
    if let Some(texture) = &doc.texture {
        scene
            .set_texture(id, Some(folder.join(texture).display().to_string()))
            .map_err(core)?;
        scene.set_tiling(id, doc.texture_tiling).map_err(core)?;
    }
    if let Some(model) = &doc.model {
        scene
            .set_model(id, Some(folder.join(model).display().to_string()))
            .map_err(core)?;
    } else {
        let geometry = folder.join("geometry.glb");
        if geometry.is_file() {
            let bytes = fs::read(&geometry).map_err(|error| io(&geometry, error))?;
            let model = carbine_glb::read(&bytes).map_err(|why| ProjectError::Glb {
                path: geometry.display().to_string(),
                why: why.to_string(),
            })?;
            if let Some(part) = model.nodes.iter().flat_map(|node| &node.parts).next() {
                let data = carbine_core::MeshData {
                    positions: part.positions.clone(),
                    normals: part.normals.clone(),
                    uvs: part.uvs.clone(),
                    indices: part.indices.clone(),
                    latlong: doc.latlong,
                };
                // The writer crossed into glTF's Y-up and the reader crossed back, so
                // the mesh is already in the node's own space.
                scene.set_mesh(id, data).map_err(core)?;
            }
        }
    }

    if let Some(entity) = &doc.entity {
        scene.set_hit_pause(id, entity.hit_pause).map_err(core)?;
        scene
            .set_stays_after_death(id, entity.stays_after_death)
            .map_err(core)?;
    }
    if let Some(field) = &doc.terrain {
        scene
            .set_terrain_size(id, Vec2::from_array(field.size))
            .map_err(core)?;
        scene.set_terrain_relief(id, field.relief).map_err(core)?;
        let _ = scene.set_terrain_quality_name(id, &field.quality);
        let _ = scene.set_terrain_biome_name(id, &field.biome);
        scene.set_terrain_seed(id, Seed(field.seed)).map_err(core)?;
        scene
            .set_terrain_tree_count(id, field.trees)
            .map_err(core)?;
    }
    if let Some(sound) = &doc.sound {
        if let Some(source) = &sound.source {
            scene
                .set_sound_source(id, Some(folder.join(source).display().to_string()))
                .map_err(core)?;
        }
        scene.set_sound_volume(id, sound.volume).map_err(core)?;
        scene.set_sound_looping(id, sound.looping).map_err(core)?;
        scene.set_sound_spatial(id, sound.spatial).map_err(core)?;
    }
    if let Some(video) = &doc.video {
        if let Some(source) = &video.source {
            scene
                .set_video_source(id, Some(folder.join(source).display().to_string()))
                .map_err(core)?;
        }
        scene.set_video_volume(id, video.volume).map_err(core)?;
        scene.set_video_looping(id, video.looping).map_err(core)?;
        scene.set_video_spatial(id, video.spatial).map_err(core)?;
    }
    if let Some(particles) = &doc.particles {
        let _ = scene.set_particle_shape(id, &particles.shape);
        scene
            .set_particle_count(id, particles.count)
            .map_err(core)?;
        scene.set_particle_size(id, particles.size).map_err(core)?;
        scene
            .set_particle_speed(id, particles.speed)
            .map_err(core)?;
        scene
            .set_particle_direction(id, Vec3::from_array(particles.direction))
            .map_err(core)?;
        scene
            .set_particle_area(id, Vec3::from_array(particles.area))
            .map_err(core)?;
        scene
            .set_particle_lifetime(id, particles.lifetime)
            .map_err(core)?;
        scene
            .set_particle_seed(id, Seed(particles.seed))
            .map_err(core)?;
        scene
            .set_particles_active(id, particles.active)
            .map_err(core)?;
        scene
            .set_particles_collide(id, particles.collide)
            .map_err(core)?;
        scene
            .set_particle_splash(id, particles.splash)
            .map_err(core)?;
        scene
            .set_particles_recycle(id, particles.recycle)
            .map_err(core)?;
        scene
            .set_particles_on_sky(id, particles.on_sky)
            .map_err(core)?;
    }
    if let Some(text) = &doc.text {
        scene
            .set_text_content(id, text.content.clone())
            .map_err(core)?;
        scene.set_text_size(id, text.size).map_err(core)?;
        scene.set_text_word_wrap(id, text.word_wrap).map_err(core)?;
        scene.set_text_width(id, text.width).map_err(core)?;
        scene.set_text_outline(id, text.outline).map_err(core)?;
        scene
            .set_text_outline_width(id, text.outline_width)
            .map_err(core)?;
        scene
            .set_text_outline_color(id, Vec3::from_array(text.outline_color))
            .map_err(core)?;
    }
    if let Some(shape) = &doc.shape {
        scene.set_corner(id, shape.corner).map_err(core)?;
        scene.set_polygon_sides(id, shape.polygon).map_err(core)?;
        scene.set_outline(id, shape.outline).map_err(core)?;
    }
    Ok(())
}

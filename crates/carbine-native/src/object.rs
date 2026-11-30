use carbine_core::{Ease, NodeId, VecField};
use pyo3::IntoPyObjectExt;
use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyAny;

use crate::math::{PyQuat, PyVec3, axis_at, extract_axes, extract_vec3, vec3_field};
use crate::mesh::PyMesh;
use crate::node_id_of;
use crate::with_scene;

/// Shared accessor bodies for the classes that wrap a scene node.
pub(crate) fn name_of(id: NodeId) -> PyResult<String> {
    with_scene(|scene| scene.name(id).map(str::to_owned))
}

pub(crate) fn set_name_on(id: NodeId, value: String) -> PyResult<()> {
    with_scene(|scene| scene.set_name(id, value))
}

pub(crate) fn kind_of(id: NodeId) -> PyResult<String> {
    with_scene(|scene| scene.kind(id).map(str::to_owned))
}

fn finite_text_number(value: f64) -> PyResult<f32> {
    let value = value as f32;
    if !value.is_finite() {
        return Err(PyValueError::new_err("Text numbers must be finite"));
    }
    Ok(value)
}

pub(crate) fn vec3_of(id: NodeId, field: VecField) -> PyResult<PyVec3> {
    vec3_field(id, field)
}

pub(crate) fn set_vec3(id: NodeId, field: VecField, value: &Bound<'_, PyAny>) -> PyResult<()> {
    let axes = extract_axes(value)?;
    for (index, given) in axes.into_iter().enumerate() {
        let Some(value) = given else { continue };
        with_scene(|scene| scene.set_vec_field_axis(id, field, axis_at(index), value))?;
    }
    Ok(())
}

/// Reading the axes one at a time keeps an axis the object already has, so an
/// assignment can name only what it wants to change.
pub(crate) fn set_rotation(id: NodeId, value: &Bound<'_, PyAny>) -> PyResult<()> {
    if let Ok(rotation) = value.extract::<PyRef<'_, PyQuat>>() {
        return with_scene(|scene| scene.set_rotation(id, rotation.value()));
    }
    set_vec3(id, VecField::RotationEuler, value)
}

/// The image a node is skinned with, as a path. `None` paints it in its own
/// color again.
pub(crate) fn texture_of(id: NodeId) -> PyResult<Option<String>> {
    with_scene(|scene| scene.texture(id))
}

pub(crate) fn set_texture_on(id: NodeId, value: Option<String>) -> PyResult<()> {
    with_scene(|scene| scene.set_texture(id, value))
}

/// How many meters of the object one tile of its skin covers. Nil is the whole
/// picture across the face, which is how a model's own UVs are already laid out.
pub(crate) fn tiling_of(id: NodeId) -> PyResult<f32> {
    with_scene(|scene| scene.tiling(id))
}

pub(crate) fn set_tiling_on(id: NodeId, value: f32) -> PyResult<()> {
    with_scene(|scene| scene.set_tiling(id, value))
}

/// Frame rate of a layered skin. Zero leaves the rate painted into the file in charge.
pub(crate) fn texture_fps_of(id: NodeId) -> PyResult<f32> {
    with_scene(|scene| scene.texture_fps(id))
}

pub(crate) fn set_texture_fps_on(id: NodeId, value: f32) -> PyResult<()> {
    with_scene(|scene| scene.set_texture_fps(id, value))
}

/// The model file a node wears, written back the way it was asked for. `None` is a
/// node made of Carbine's own shapes.
pub(crate) fn model_of(id: NodeId) -> PyResult<Option<String>> {
    with_scene(|scene| scene.model(id))
}

/// Hangs a `.glb` on the node as children, or takes the branch off again. The file's
/// own names survive, so `find` reaches the turret inside a tank.
pub(crate) fn set_model_on(id: NodeId, value: Option<String>) -> PyResult<()> {
    with_scene(|scene| scene.set_model(id, value))
}

/// The first node under this one carrying the name, searched down the whole branch.
pub(crate) fn find_under<'py>(
    py: Python<'py>,
    id: NodeId,
    name: &str,
) -> PyResult<Option<Bound<'py, PyAny>>> {
    let found = with_scene(|scene| scene.descendant_named(id, name))?;
    match found {
        Some(node) => handle_for(py, node).map(Some),
        None => Ok(None),
    }
}

/// Whether a node is drawn. Hiding a node hides everything under it.
pub(crate) fn visible_of(id: NodeId) -> PyResult<bool> {
    with_scene(|scene| scene.is_visible(id))
}

pub(crate) fn set_visible_on(id: NodeId, value: bool) -> PyResult<()> {
    with_scene(|scene| scene.set_visible(id, value))
}

/// How a node takes part in the physics step. An object and an entity wearing it
/// are the same node, so both handle classes show the same three knobs.
pub(crate) fn anchored_of(id: NodeId) -> PyResult<bool> {
    with_scene(|scene| scene.is_anchored(id))
}

pub(crate) fn set_anchored_on(id: NodeId, value: bool) -> PyResult<()> {
    with_scene(|scene| scene.set_anchored(id, value))
}

pub(crate) fn gravity_of(id: NodeId) -> PyResult<bool> {
    with_scene(|scene| scene.uses_gravity(id))
}

pub(crate) fn set_gravity_on(id: NodeId, value: bool) -> PyResult<()> {
    with_scene(|scene| scene.set_uses_gravity(id, value))
}

pub(crate) fn gravity_pull_of(id: NodeId) -> PyResult<f32> {
    with_scene(|scene| scene.gravity_pull(id))
}

pub(crate) fn set_gravity_pull_on(id: NodeId, value: f32) -> PyResult<()> {
    with_scene(|scene| scene.set_gravity_pull(id, value))
}

pub(crate) fn mass_of(id: NodeId) -> PyResult<f32> {
    with_scene(|scene| scene.mass(id))
}

pub(crate) fn set_mass_on(id: NodeId, value: f32) -> PyResult<()> {
    with_scene(|scene| scene.set_mass(id, value))
}

/// Sits one node in another. Both handle classes offer it, since a rider is whatever
/// walks up to the car - an actor with hit points or a plain box with a name.
pub(crate) fn sit_on(id: NodeId, seat: &Bound<'_, PyAny>) -> PyResult<()> {
    let seat = crate::node_id_of(seat)?;
    with_scene(|scene| scene.sit(id, seat))
}

/// Gets a node out of whatever it was sitting in, leaving it where the seat had it and
/// carrying the speed the seat was going.
pub(crate) fn stand_on(id: NodeId) -> PyResult<()> {
    with_scene(|scene| scene.stand(id))
}

/// Whoever is riding in this seat, as the class the rider actually is.
pub(crate) fn rider_of<'py>(py: Python<'py>, id: NodeId) -> PyResult<Option<Bound<'py, PyAny>>> {
    let seated = with_scene(|scene| scene.seated_in(id))?;
    match seated {
        Some(rider) => handle_for(py, rider).map(Some),
        None => Ok(None),
    }
}

/// Which seat this node is riding in, or `None` for a node standing on its own feet.
pub(crate) fn seat_under<'py>(py: Python<'py>, id: NodeId) -> PyResult<Option<Bound<'py, PyAny>>> {
    let seat = with_scene(|scene| scene.seat_of(id))?;
    match seat {
        Some(seat) => handle_for(py, seat).map(Some),
        None => Ok(None),
    }
}

/// Whoever is at the wheel of this vehicle - the first of its seats that drives and has
/// somebody in it.
pub(crate) fn driver_of<'py>(py: Python<'py>, id: NodeId) -> PyResult<Option<Bound<'py, PyAny>>> {
    let driver = with_scene(|scene| scene.vehicle_driver(id))?;
    match driver {
        Some(driver) => handle_for(py, driver).map(Some),
        None => Ok(None),
    }
}

/// Node color from a Vec3, RGB tuple, named color or hex string.
pub(crate) fn set_color_on(id: NodeId, value: &Bound<'_, PyAny>) -> PyResult<()> {
    if let Ok(hex) = value.extract::<String>() {
        return with_scene(|scene| scene.set_color_hex(id, &hex));
    }
    set_vec3(id, VecField::Color, value)
}

/// Whether the solver holds this body apart from the others. Nothing collides
/// until a script switches it on, and switching it off keeps the shape.
pub(crate) fn collision_of(id: NodeId) -> PyResult<bool> {
    with_scene(|scene| scene.has_collision(id))
}

pub(crate) fn set_collision_on(id: NodeId, value: bool) -> PyResult<()> {
    with_scene(|scene| scene.set_collision(id, value))
}

/// The way the body is read by the solver, as a name: box, sphere or mesh.
pub(crate) fn collider_type_of(id: NodeId) -> PyResult<String> {
    with_scene(|scene| Ok(scene.collision_type(id)?.name().to_owned()))
}

pub(crate) fn set_collider_type_on(id: NodeId, name: &str) -> PyResult<()> {
    with_scene(|scene| scene.set_collision_type_name(id, name))
}

/// Whoever this node rode into during the last step, handed back as the class it
/// actually is: an Entity for an actor, an Object for scenery.
pub(crate) fn touching_handles<'py>(
    py: Python<'py>,
    id: NodeId,
) -> PyResult<Vec<Bound<'py, PyAny>>> {
    let touched = with_scene(|scene| Ok(scene.touches(id)))?;
    handles_for(py, touched)
}

/// A node handed back as the class it actually is: a Particle when it flies a
/// crowd, an Entity when it carries hit points, a Terrain when it is ground to walk
/// on, an Object otherwise. They all compare equal to each other, so a script can
/// keep comparing handles against handles.
pub(crate) fn handle_for<'py>(py: Python<'py>, node: NodeId) -> PyResult<Bound<'py, PyAny>> {
    if with_scene(|scene| scene.is_particle_system(node))? {
        crate::procedural::Particle::from_id(node).into_bound_py_any(py)
    } else if with_scene(|scene| scene.is_entity(node))? {
        crate::entity::Entity::from_id(node).into_bound_py_any(py)
    } else if with_scene(|scene| scene.is_terrain(node))? {
        crate::procedural::Terrain::from_id(node).into_bound_py_any(py)
    } else if with_scene(|scene| scene.is_sound(node))? {
        crate::sound::Sound::from_id(node).into_bound_py_any(py)
    } else if with_scene(|scene| scene.is_video(node))? {
        crate::video::Video::from_id(node).into_bound_py_any(py)
    } else {
        Object::from_id(node).into_bound_py_any(py)
    }
}

pub(crate) fn handles_for<'py>(
    py: Python<'py>,
    nodes: Vec<NodeId>,
) -> PyResult<Vec<Bound<'py, PyAny>>> {
    nodes.into_iter().map(|node| handle_for(py, node)).collect()
}

/// The node behind any handle class: an object, the entity wearing it, a particle
/// system and a map are all nodes, so they compare equal.
pub(crate) fn handle_id(value: &Bound<'_, PyAny>) -> Option<NodeId> {
    if let Ok(object) = value.extract::<PyRef<'_, Object>>() {
        return Some(object.node_id());
    }
    if let Ok(entity) = value.extract::<PyRef<'_, crate::entity::Entity>>() {
        return Some(entity.node_id());
    }
    if let Ok(crowd) = value.extract::<PyRef<'_, crate::procedural::Particle>>() {
        return Some(crowd.node_id());
    }
    if let Ok(map) = value.extract::<PyRef<'_, crate::procedural::Terrain>>() {
        return Some(map.node_id());
    }
    if let Ok(sound) = value.extract::<PyRef<'_, crate::sound::Sound>>() {
        return Some(sound.node_id());
    }
    value
        .extract::<PyRef<'_, crate::video::Video>>()
        .ok()
        .map(|video| video.node_id())
}

/// The node this one hangs under, as the class it is. Every node in a scene has a
/// parent except the root itself, which answers `None`.
pub(crate) fn parent_of<'py>(py: Python<'py>, id: NodeId) -> PyResult<Option<Bound<'py, PyAny>>> {
    let parent = with_scene(|scene| scene.parent(id))?;
    match parent {
        Some(parent) => handle_for(py, parent).map(Some),
        None => Ok(None),
    }
}

/// `None` sends the node to the scene root, which is where a detached node stops
/// moving with the branch it came off.
pub(crate) fn set_parent_on(id: NodeId, value: Option<&Bound<'_, PyAny>>) -> PyResult<()> {
    let parent = value.map(node_id_of).transpose()?;
    with_scene(|scene| scene.reparent(id, parent))
}

/// The nodes under this one, in the order they are walked - which is also the
/// order UI elements are painted in.
pub(crate) fn children_of<'py>(py: Python<'py>, id: NodeId) -> PyResult<Vec<Bound<'py, PyAny>>> {
    let kids = with_scene(|scene| scene.children(id))?;
    handles_for(py, kids)
}

/// Reads any one handle or a run of them, since a child list is written both
/// ways: `panel.children = [a, b]` and `panel.children = sphere`.
fn child_ids(value: &Bound<'_, PyAny>) -> PyResult<Vec<NodeId>> {
    if let Some(id) = handle_id(value) {
        return Ok(vec![id]);
    }
    let mut kids = Vec::new();
    let items = value
        .try_iter()
        .map_err(|_| PyTypeError::new_err(NODE_LIST))?;
    for item in items {
        let item = item.map_err(|_| PyTypeError::new_err(NODE_LIST))?;
        kids.push(node_id_of(&item)?);
    }
    Ok(kids)
}

const NODE_LIST: &str = "expected an Object, an Entity or a Particle, or a list of them";

/// Replaces the child list. Left-out children move to the scene root rather than
/// being destroyed, and nodes newly listed are adopted.
pub(crate) fn set_children_on(id: NodeId, value: &Bound<'_, PyAny>) -> PyResult<()> {
    let kids = child_ids(value)?;
    with_scene(|scene| scene.set_children(id, &kids))
}

pub(crate) fn add_child_on(id: NodeId, value: &Bound<'_, PyAny>) -> PyResult<()> {
    let child = node_id_of(value)?;
    with_scene(|scene| scene.add_child(id, child))
}

/// Takes a child off this node and hangs it on the scene root. It is removed from
/// the branch, not from the world: `destroy` is the call that means that.
pub(crate) fn remove_child_on(id: NodeId, value: &Bound<'_, PyAny>) -> PyResult<()> {
    let child = node_id_of(value)?;
    with_scene(|scene| scene.remove_child(id, child))
}

/// The authored world: geometry, transform, color. Objects are not
/// replicated and are not damageable; entities are.
#[pyclass(module = "carbine", name = "Object")]
#[derive(Clone)]
pub struct Object {
    id: NodeId,
}

impl Object {
    pub(crate) fn from_id(id: NodeId) -> Self {
        Self { id }
    }

    pub(crate) fn node_id(&self) -> NodeId {
        self.id
    }
}

#[pymethods]
impl Object {
    #[getter]
    fn id(&self) -> u64 {
        self.id.0
    }

    #[getter]
    fn name(&self) -> PyResult<String> {
        name_of(self.id)
    }

    #[setter]
    fn set_name(&self, value: String) -> PyResult<()> {
        set_name_on(self.id, value)
    }

    #[getter]
    fn kind(&self) -> PyResult<String> {
        kind_of(self.id)
    }

    /// The node this one hangs under, which moves it along with its own transform.
    /// Only the scene root answers None.
    #[getter]
    fn parent<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        parent_of(py, self.id)
    }

    #[setter]
    fn set_parent(&self, value: Option<Bound<'_, PyAny>>) -> PyResult<()> {
        set_parent_on(self.id, value.as_ref())
    }

    /// What hangs under this node, in the order it is walked and painted. Writing
    /// either a list or one node replaces the branch: the order given becomes the
    /// order walked, unlisted children move to the scene root, and a node named
    /// here but hanging elsewhere is adopted. Nothing is destroyed.
    #[getter]
    fn children<'py>(&self, py: Python<'py>) -> PyResult<Vec<Bound<'py, PyAny>>> {
        children_of(py, self.id)
    }

    #[setter]
    fn set_children(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        set_children_on(self.id, &value)
    }

    /// Hangs another node under this one, at the end of the children, so it starts
    /// riding along with this node's transform.
    #[pyo3(name = "addChild")]
    fn add_child(&self, child: Bound<'_, PyAny>) -> PyResult<()> {
        add_child_on(self.id, &child)
    }

    /// Takes a child off this node and hangs it on the scene root. It leaves the
    /// branch, not the world - `destroy` is the call that means that.
    #[pyo3(name = "removeChild")]
    fn remove_child(&self, child: Bound<'_, PyAny>) -> PyResult<()> {
        remove_child_on(self.id, &child)
    }

    /// Meters from the scene origin.
    #[getter]
    fn position(&self) -> PyResult<PyVec3> {
        vec3_of(self.id, VecField::Position)
    }

    #[setter]
    fn set_position(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        set_vec3(self.id, VecField::Position, &value)
    }

    /// Text font size in pixels (1..400), otherwise live (length, width, height).
    #[getter]
    fn size<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        if with_scene(|scene| scene.is_text(self.id))? {
            with_scene(|scene| scene.text_size(self.id))?.into_bound_py_any(py)
        } else {
            vec3_of(self.id, VecField::Size)?.into_bound_py_any(py)
        }
    }

    #[setter]
    fn set_size(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        if with_scene(|scene| scene.is_text(self.id))? {
            let size = finite_text_number(value.extract::<f64>()?)?;
            with_scene(|scene| scene.set_text_size(self.id, size))
        } else {
            set_vec3(self.id, VecField::Size, &value)
        }
    }

    #[getter]
    fn scale(&self) -> PyResult<PyVec3> {
        vec3_of(self.id, VecField::Scale)
    }

    #[setter]
    fn set_scale(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        set_vec3(self.id, VecField::Scale, &value)
    }

    #[getter]
    fn rotation(&self) -> PyResult<PyQuat> {
        let rotation = with_scene(|scene| scene.rotation(self.id))?;
        Ok(PyQuat::from_value(rotation))
    }

    /// Accepts a `Quat`, or euler degrees as `(x, y, z)` where any axis may be
    /// `...` to keep the angle it already has.
    #[setter]
    fn set_rotation(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        set_rotation(self.id, &value)
    }

    /// Euler angles in degrees.
    #[getter(rotationEuler)]
    fn rotation_euler(&self) -> PyResult<PyVec3> {
        vec3_of(self.id, VecField::RotationEuler)
    }

    #[setter(rotationEuler)]
    fn set_rotation_euler(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        set_vec3(self.id, VecField::RotationEuler, &value)
    }

    /// sRGB channels in 0..1.
    #[getter]
    fn color(&self) -> PyResult<PyVec3> {
        vec3_of(self.id, VecField::Color)
    }

    /// Accepts Vec3, RGB tuples, named colors or hex strings with optional alpha.
    #[setter]
    fn set_color(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        set_color_on(self.id, &value)
    }

    /// The color as `#rrggbb`, the way a design tool writes it.
    #[getter(colorHex)]
    fn color_hex(&self) -> PyResult<String> {
        with_scene(|scene| scene.color_hex(self.id))
    }

    /// What a light shines as: `"point"` for a lamp giving light out of one place,
    /// `"sun"` for daylight thrown from everywhere in one direction. Read, not
    /// written: the sun the world is lit by is the one the scene was born with.
    #[getter]
    fn shape(&self) -> PyResult<String> {
        with_scene(|scene| Ok(scene.light_shape(self.id)?.name().to_owned()))
    }

    /// How strongly a light lights, where 1 is what it was born with. Past that it is
    /// brighter, and 0 leaves it dark. Light nodes only.
    #[getter]
    fn brightness(&self) -> PyResult<f32> {
        with_scene(|scene| scene.brightness(self.id))
    }

    #[setter]
    fn set_brightness(&self, value: f32) -> PyResult<()> {
        with_scene(|scene| scene.set_brightness(self.id, value))
    }

    /// Meters of world a lamp reaches: past the end of it it lights nothing at all.
    #[getter]
    fn reach(&self) -> PyResult<f32> {
        with_scene(|scene| scene.reach(self.id))
    }

    #[setter]
    fn set_reach(&self, value: f32) -> PyResult<()> {
        with_scene(|scene| scene.set_reach(self.id, value))
    }

    /// Whether this node answers a wheel, which is all that makes one a vehicle.
    /// `new("Vehicle")` reads true from the first moment; anything else - a cube, a
    /// loaded tank, a horse - writes true to hang a drive on it and false to take it off
    /// again. A drive asks nothing else of the node it is put on: the size, the collider
    /// and the gravity a script wrote stay as they were. The knobs below only answer to a
    /// script once this reads true, and a driver seat only drives from here up.
    #[getter]
    fn driveable(&self) -> PyResult<bool> {
        with_scene(|scene| scene.driveable(self.id))
    }

    #[setter]
    fn set_driveable(&self, value: bool) -> PyResult<()> {
        with_scene(|scene| scene.set_driveable(self.id, value))
    }

    /// How this light lays what it gives: `"straight"` or `"blocky"`. A light nobody
    /// wrote on follows `carbine.lightType`, the world's own answer.
    ///
    /// On a vehicle the same word is how it handles: `"arcade"`, where the nose decides
    /// the line, or `"drift"`, where the tyres can be beaten and the car slides across
    /// it. `carbine.handlingTypes()` lists those.
    #[getter]
    fn r#type(&self) -> PyResult<String> {
        with_scene(|scene| {
            if scene.is_vehicle(self.id)? {
                return Ok(scene.handling(self.id)?.name().to_owned());
            }
            Ok(scene.light_type(self.id)?.name().to_owned())
        })
    }

    #[setter]
    fn set_type(&self, name: &str) -> PyResult<()> {
        with_scene(|scene| {
            if scene.is_vehicle(self.id)? {
                return scene.set_handling_name(self.id, name);
            }
            scene.set_light_type_name(self.id, name)
        })
    }

    /// Meters per second a full throttle is chasing. Light nodes and world objects
    /// refuse it; only a vehicle has a top end.
    #[getter(topSpeed)]
    fn top_speed(&self) -> PyResult<f32> {
        with_scene(|scene| scene.top_speed(self.id))
    }

    #[setter(topSpeed)]
    fn set_top_speed(&self, value: f64) -> PyResult<()> {
        with_scene(|scene| scene.set_top_speed(self.id, value as f32))
    }

    /// Degrees per second the nose turns at full lock.
    #[getter(turnRate)]
    fn turn_rate(&self) -> PyResult<f32> {
        with_scene(|scene| scene.turn_rate(self.id))
    }

    #[setter(turnRate)]
    fn set_turn_rate(&self, value: f64) -> PyResult<()> {
        with_scene(|scene| scene.set_turn_rate(self.id, value as f32))
    }

    /// How much of a sideways shove the tyres keep hold of, 0 to 1. On a drift car it
    /// is the difference between ice and gripper tarmac; an arcade car reads it as one.
    #[getter]
    fn grip(&self) -> PyResult<f32> {
        with_scene(|scene| scene.grip(self.id))
    }

    #[setter]
    fn set_grip(&self, value: f64) -> PyResult<()> {
        with_scene(|scene| scene.set_grip(self.id, value as f32))
    }

    /// What the driver is asking for, all three between -1 and 1 and nothing else: the
    /// accelerator forwards, the wheel across, the brake down. They are wishes, not
    /// speeds - the handling works out from them where the car goes - and a script that
    /// reads the keyboard writes them every frame.
    #[getter]
    fn throttle(&self) -> PyResult<f32> {
        with_scene(|scene| scene.throttle(self.id))
    }

    #[setter]
    fn set_throttle(&self, value: f64) -> PyResult<()> {
        with_scene(|scene| scene.set_throttle(self.id, value as f32))
    }

    #[getter]
    fn steer(&self) -> PyResult<f32> {
        with_scene(|scene| scene.steer(self.id))
    }

    #[setter]
    fn set_steer(&self, value: f64) -> PyResult<()> {
        with_scene(|scene| scene.set_steer(self.id, value as f32))
    }

    #[getter]
    fn brake(&self) -> PyResult<f32> {
        with_scene(|scene| scene.brake(self.id))
    }

    #[setter]
    fn set_brake(&self, value: f64) -> PyResult<()> {
        with_scene(|scene| scene.set_brake(self.id, value as f32))
    }

    /// Whoever is at the wheel: the first of this vehicle's seats that drives and has
    /// somebody in it. `None` for a car nobody has sat in; anything that is not a
    /// vehicle refuses, the way the knobs above do.
    #[getter]
    fn driver<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        driver_of(py, self.id)
    }

    /// Whether this seat drives what it hangs on: true for a `DriverSeat`, false for a
    /// plain `Seat`. Read, not written - the kind word said it when the node was made.
    /// A node that is not a seat refuses.
    #[getter]
    fn drives(&self) -> PyResult<bool> {
        with_scene(|scene| scene.seat_drives(self.id))
    }

    /// Whoever is riding in this seat, as the handle the rider really is. None while it
    /// is empty; a node that is not a seat refuses, the way `drives` does.
    #[getter]
    fn seated<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        rider_of(py, self.id)
    }

    /// Which seat this node is riding in, or None for a node standing on its own feet.
    #[getter(seatedIn)]
    fn seated_in<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        seat_under(py, self.id)
    }

    /// Sits this node in a seat. The rider stays on its own branch, with its own name
    /// and children, and the step holds it at the seat's place for as long as it is in;
    /// nothing is re-parented. Whoever was in that seat before gets out.
    fn sit(&self, seat: &Bound<'_, PyAny>) -> PyResult<()> {
        sit_on(self.id, seat)
    }

    /// Gets this node out of whatever it was sitting in, leaving it exactly where the
    /// seat had it and keeping the speed the seat was going - so stepping out of a
    /// moving car is a moment of running. Standing on your own feet is not an error;
    /// the same key is safe for both ways.
    fn stand(&self) -> PyResult<()> {
        stand_on(self.id)
    }

    /// How round the corners are, in pixels. UI elements only.
    #[getter]
    fn corner(&self) -> PyResult<f32> {
        with_scene(|scene| scene.corner(self.id))
    }

    #[setter]
    fn set_corner(&self, corner: f32) -> PyResult<()> {
        with_scene(|scene| scene.set_corner(self.id, corner))
    }

    /// Polygon sides: 4 fills the box, 3 is a triangle, 64 reads as a circle.
    #[getter]
    fn polygon(&self) -> PyResult<u32> {
        with_scene(|scene| scene.polygon_sides(self.id))
    }

    #[setter]
    fn set_polygon(&self, sides: u32) -> PyResult<()> {
        with_scene(|scene| scene.set_polygon_sides(self.id, sides))
    }

    /// Text's black outline toggle, otherwise shape outline thickness in pixels.
    #[getter]
    fn outline<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        if with_scene(|scene| scene.is_text(self.id))? {
            with_scene(|scene| scene.text_outline(self.id))?.into_bound_py_any(py)
        } else {
            with_scene(|scene| scene.outline(self.id))?.into_bound_py_any(py)
        }
    }

    #[setter]
    fn set_outline(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        if with_scene(|scene| scene.is_text(self.id))? {
            let enabled = value.extract::<bool>()?;
            with_scene(|scene| scene.set_text_outline(self.id, enabled))
        } else {
            let thickness = value.extract::<f32>()?;
            with_scene(|scene| scene.set_outline(self.id, thickness))
        }
    }

    /// The displayed string; Text nodes only.
    #[getter]
    fn content(&self) -> PyResult<String> {
        with_scene(|scene| scene.text_content(self.id).map(str::to_owned))
    }

    #[setter]
    fn set_content(&self, value: String) -> PyResult<()> {
        with_scene(|scene| scene.set_text_content(self.id, value))
    }

    /// Whether Text wraps at its width.
    #[getter(wordWrap)]
    fn word_wrap(&self) -> PyResult<bool> {
        with_scene(|scene| scene.text_word_wrap(self.id))
    }

    #[setter(wordWrap)]
    fn set_word_wrap(&self, value: bool) -> PyResult<()> {
        with_scene(|scene| scene.set_text_word_wrap(self.id, value))
    }

    /// Text wrapping width in pixels, clamped to 1..16384.
    #[getter]
    fn width(&self) -> PyResult<f32> {
        with_scene(|scene| scene.text_width(self.id))
    }

    #[setter]
    fn set_width(&self, value: f64) -> PyResult<()> {
        let width = finite_text_number(value)?;
        with_scene(|scene| scene.set_text_width(self.id, width))
    }

    /// Text outline thickness in pixels, clamped to 0..32.
    #[getter(outlineWidth)]
    fn outline_width(&self) -> PyResult<f32> {
        with_scene(|scene| scene.text_outline_width(self.id))
    }

    #[setter(outlineWidth)]
    fn set_outline_width(&self, value: f64) -> PyResult<()> {
        let width = finite_text_number(value)?;
        with_scene(|scene| scene.set_text_outline_width(self.id, width))
    }

    /// The color the glyph outline is drawn in. A writer usually picks a darker
    /// shade of `color`, so white text keeps a black edge and green text a dark
    /// green one. Text nodes only; accepts Vec3, RGB tuples, named colors or hex.
    #[getter(outlineColor)]
    fn outline_color(&self) -> PyResult<PyVec3> {
        let color = with_scene(|scene| scene.text_outline_color(self.id))?;
        Ok(PyVec3::plain(color))
    }

    #[setter(outlineColor)]
    fn set_outline_color(&self, value: Bound<'_, PyAny>) -> PyResult<()> {
        if !with_scene(|scene| scene.is_text(self.id))? {
            return Err(PyValueError::new_err(
                "outlineColor is a Text property; shapes stroke with `outline`",
            ));
        }
        if let Ok(hex) = value.extract::<String>() {
            return with_scene(|scene| scene.set_text_outline_color_hex(self.id, &hex));
        }
        let color = extract_vec3(&value)?;
        with_scene(|scene| scene.set_text_outline_color(self.id, color))
    }

    /// Opacity from 0 (invisible) to 255 (opaque).
    #[getter]
    fn transparent(&self) -> PyResult<f32> {
        with_scene(|scene| scene.alpha(self.id))
    }

    #[setter]
    fn set_transparent(&self, alpha: f64) -> PyResult<()> {
        let alpha = if with_scene(|scene| scene.is_text(self.id))? {
            finite_text_number(alpha)?
        } else {
            alpha as f32
        };
        with_scene(|scene| scene.set_alpha(self.id, alpha))
    }

    /// The image painted over the object's own color, as a path. Assign a
    /// string to skin it, `None` to paint it flat again.
    #[getter]
    fn texture(&self) -> PyResult<Option<String>> {
        texture_of(self.id)
    }

    #[setter]
    fn set_texture(&self, value: Option<String>) -> PyResult<()> {
        set_texture_on(self.id, value)
    }

    /// How many meters of this object one tile of its skin covers, so a picture
    /// stays the size it was painted for instead of stretching over a longer face.
    /// `0` writes the whole picture across each face instead.
    #[getter(textureTiling)]
    fn texture_tiling(&self) -> PyResult<f32> {
        tiling_of(self.id)
    }

    #[setter(textureTiling)]
    fn set_texture_tiling(&self, value: f64) -> PyResult<()> {
        set_tiling_on(self.id, value as f32)
    }

    /// Frame rate of a layered skin, in frames per second. Zero uses the rate
    /// painted into the file, so a flipbook animates without a script.
    #[getter(textureFps)]
    fn texture_fps(&self) -> PyResult<f32> {
        texture_fps_of(self.id)
    }

    #[setter(textureFps)]
    fn set_texture_fps(&self, value: f64) -> PyResult<()> {
        set_texture_fps_on(self.id, value as f32)
    }

    /// The model this object wears, as the path it was asked for. Assign a `.glb`
    /// to hang the file's own nodes under this one - a whole vehicle, with its
    /// turrets and seats still separate objects - and `None` to take them off.
    /// `path#Name` hangs one named branch of a file that holds several models.
    #[getter]
    fn model(&self) -> PyResult<Option<String>> {
        model_of(self.id)
    }

    #[setter]
    fn set_model(&self, value: Option<String>) -> PyResult<()> {
        set_model_on(self.id, value)
    }

    /// The first node under this one carrying the name, searching the whole branch
    /// rather than one level. An import names what it holds, so this is how a script
    /// gets hold of a door, a turret or a seat again.
    fn find<'py>(&self, py: Python<'py>, name: String) -> PyResult<Option<Bound<'py, PyAny>>> {
        find_under(py, self.id, &name)
    }

    /// Whether the object is drawn at all. False hides it and everything pinned
    /// under it, which is how a first person player wears a body it cannot see.
    #[getter]
    fn visible(&self) -> PyResult<bool> {
        visible_of(self.id)
    }

    #[setter]
    fn set_visible(&self, value: bool) -> PyResult<()> {
        set_visible_on(self.id, value)
    }

    /// Pinned: gravity and the solver leave the object exactly where it is.
    #[getter]
    fn anchored(&self) -> PyResult<bool> {
        anchored_of(self.id)
    }

    #[setter]
    fn set_anchored(&self, value: bool) -> PyResult<()> {
        set_anchored_on(self.id, value)
    }

    /// Whether `Scene::step` pulls this object down. False by default.
    #[getter]
    fn gravity(&self) -> PyResult<bool> {
        gravity_of(self.id)
    }

    #[setter]
    fn set_gravity(&self, value: bool) -> PyResult<()> {
        set_gravity_on(self.id, value)
    }

    /// Meters per second squared. 10 is Earth, 1.6 the Moon, 0 lets it hang.
    #[getter(gravityPull)]
    fn gravity_pull(&self) -> PyResult<f32> {
        gravity_pull_of(self.id)
    }

    #[setter(gravityPull)]
    fn set_gravity_pull(&self, value: f64) -> PyResult<()> {
        set_gravity_pull_on(self.id, value as f32)
    }

    /// Kilograms. Left unwritten, an object weighs its box at two hundred
    /// kilograms to the cubic meter, so a meter cube is 200.
    #[getter]
    fn mass(&self) -> PyResult<f32> {
        mass_of(self.id)
    }

    #[setter]
    fn set_mass(&self, value: f64) -> PyResult<()> {
        set_mass_on(self.id, value as f32)
    }

    /// In the solver, or out of it. False until a script says otherwise, and a
    /// body that never asked falls straight through everything.
    #[getter]
    fn collision(&self) -> PyResult<bool> {
        collision_of(self.id)
    }

    #[setter]
    fn set_collision(&self, value: bool) -> PyResult<()> {
        set_collision_on(self.id, value)
    }

    /// How the solver reads this body: "box", "sphere" or "mesh". A box is the
    /// `size` drawn around it, a sphere a ball as wide as its widest way, and a
    /// mesh the body's own surfaces, each one a solid the solver asks separately -
    /// so the room inside a loaded vehicle is empty rather than filled with a brick.
    /// Writing a name switches collisions on; the type it answers with before that
    /// is the one the body would get.
    #[getter(collisionType)]
    fn collision_type(&self) -> PyResult<String> {
        collider_type_of(self.id)
    }

    #[setter(collisionType)]
    fn set_collision_type(&self, name: &str) -> PyResult<()> {
        set_collider_type_on(self.id, name)
    }

    /// Whatever this body rode into during the last step, as the handle class it
    /// is. Empty until something has actually been touching it.
    fn touching<'py>(&self, py: Python<'py>) -> PyResult<Vec<Bound<'py, PyAny>>> {
        touching_handles(py, self.id)
    }

    #[getter]
    fn mesh(&self) -> PyResult<PyMesh> {
        let data = with_scene(|scene| scene.mesh(self.id))?;
        Ok(PyMesh::from_data(data))
    }

    fn destroy(&self) -> PyResult<()> {
        with_scene(|scene| scene.destroy(self.id))
    }

    /// Starts a value flowing to another over `duration` seconds. Name exactly one
    /// of `position`, `scale` or `size`; `easing` is `smooth` (the default) or
    /// `linear`. Works on world objects and overlay elements alike.
    #[pyo3(signature = (*, position=None, scale=None, size=None, duration=1.0, easing="smooth"))]
    fn animate(
        &self,
        position: Option<Bound<'_, PyAny>>,
        scale: Option<Bound<'_, PyAny>>,
        size: Option<Bound<'_, PyAny>>,
        duration: f64,
        easing: &str,
    ) -> PyResult<()> {
        let (field, value) = if let Some(value) = position {
            (VecField::Position, crate::math::extract_vec3(&value)?)
        } else if let Some(value) = scale {
            (VecField::Scale, crate::math::extract_vec3(&value)?)
        } else if let Some(value) = size {
            (VecField::Size, crate::math::extract_vec3(&value)?)
        } else {
            return Err(PyValueError::new_err(
                "name one of position, scale or size to animate",
            ));
        };
        let ease = Ease::from_name(easing)
            .ok_or_else(|| PyValueError::new_err("easing is smooth or linear"))?;
        with_scene(|scene| {
            scene.animate(
                self.id,
                field,
                value,
                if duration.is_finite() {
                    duration.max(0.0) as f32
                } else {
                    0.0
                },
                ease,
            )
        })
    }

    /// Cancels a running animation, leaving the node where it currently stands.
    #[pyo3(name = "stopAnimation")]
    fn stop_animation(&self) -> PyResult<()> {
        with_scene(|scene| scene.stop_animation(self.id))
    }

    /// On a skyceiling: whether writing a very low height prints a warning.
    /// Other objects report the default `True` and cannot write it.
    #[getter(warnIfLow)]
    fn warn_if_low(&self) -> PyResult<bool> {
        with_scene(|scene| scene.skyceiling_warn_if_low(self.id))
    }

    #[setter(warnIfLow)]
    fn set_warn_if_low(&self, warn: bool) -> PyResult<()> {
        with_scene(|scene| scene.set_skyceiling_warn_if_low(self.id, warn))
    }

    fn __repr__(&self) -> String {
        match with_scene(|scene| {
            Ok((
                scene.name(self.id)?.to_owned(),
                scene.kind(self.id)?.to_owned(),
            ))
        }) {
            Ok((name, kind)) => format!("<Object \"{name}\" kind=\"{kind}\" id={}>", self.id.0),
            Err(_) => format!("<Object destroyed id={}>", self.id.0),
        }
    }

    fn __eq__(&self, other: &Bound<'_, PyAny>) -> bool {
        handle_id(other) == Some(self.id)
    }

    fn __hash__(&self) -> u64 {
        self.id.0
    }
}

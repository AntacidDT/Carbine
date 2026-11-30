//! The pieces a world is made of when a script asks for one.
//!
//! `carbine.new("World")` lays a world node with a green groundplane, an invisible
//! sky ceiling, a sun, a sky and a spawn point. These are ordinary authored nodes:
//! they can be moved (within their rules), skinned, parented and destroyed. The
//! engine only gives special meaning to the sky ceiling's height and the spawn
//! point's place.

use bevy_ecs::prelude::Component;
use glam::Vec3;

use crate::node::{NodeId, NodeKind, Scene, SceneError, Transform, VecField};
use crate::primitives;

pub const WORLD_KIND: &str = "world";
pub const GROUNDPLANE_KIND: &str = "groundplane";
pub const SKYCEILING_KIND: &str = "skyceiling";
pub const SKY_KIND: &str = "sky";
pub const SPAWNPOINT_KIND: &str = "spawnpoint";

/// How high the sky starts when a world is laid, in meters.
pub const DEFAULT_SKY_CEILING: f32 = 3_000.0;

/// Below this the sky is too close to the ground to rain or snow properly.
pub const LOW_SKY_CEILING: f32 = 15.0;

/// The marker on a node that the engine draws weather down from. Its place in x and
/// y follows the viewer; only its height is a script's to write.
#[derive(Clone, Copy, Component)]
pub(crate) struct SkyCeiling {
    pub(crate) warn_if_low: bool,
}

impl Default for SkyCeiling {
    fn default() -> Self {
        Self { warn_if_low: true }
    }
}

/// The spot where an entity with no place of its own comes into the world.
#[derive(Clone, Copy, Component)]
pub(crate) struct SpawnPoint;

impl Scene {
    /// Lays a world: one root holding the five things every playable world starts
    /// with. The existing sun is adopted rather than duplicated, so there is still
    /// exactly one light the daylight is thrown by.
    pub fn create_world(
        &mut self,
        name: Option<String>,
        parent: Option<NodeId>,
    ) -> Result<NodeId, SceneError> {
        let root = self.create_model(Some(name.unwrap_or_else(|| "World".to_owned())), parent)?;
        let entity = self.entity(root)?;
        self.world
            .entity_mut(entity)
            .insert(NodeKind(WORLD_KIND.to_owned()));

        self.create_groundplane(Some("Groundplane".to_owned()), Some(root))?;
        self.create_skyceiling(Some("Skyceiling".to_owned()), Some(root))?;
        self.create_sky(Some("Sky".to_owned()), Some(root))?;
        self.create_spawnpoint(Some("Spawnpoint".to_owned()), Some(root))?;
        // The sun stays at the scene root: a world is content, and destroying it
        // must not take the daylight with it.
        Ok(root)
    }

    /// A green floor under everything. It is authored content, so a script can hide
    /// it, skin it or delete it like any other object.
    pub fn create_groundplane(
        &mut self,
        name: Option<String>,
        parent: Option<NodeId>,
    ) -> Result<NodeId, SceneError> {
        let data = primitives::build("plane").ok_or(SceneError::MissingComponent)?;
        let id = self.spawn(
            GROUNDPLANE_KIND,
            Some(name.unwrap_or_else(|| "Groundplane".to_owned())),
            parent,
            data,
        );
        self.set_vec_field(id, VecField::Size, Vec3::new(1_000.0, 1_000.0, 1.0))?;
        // The plane is a meter thick: sit it so its upper surface is exactly the
        // flat floor a walker stands on, not half a meter inside it.
        self.set_vec_field(
            id,
            VecField::Position,
            Vec3::new(0.0, 0.0, self.ground_height() - 0.5),
        )?;
        self.set_vec_field(id, VecField::Color, Vec3::new(0.27, 0.55, 0.27))?;
        self.set_anchored(id, true)?;
        let entity = self.entity(id)?;
        self.world
            .entity_mut(entity)
            .insert(NodeKind(GROUNDPLANE_KIND.to_owned()));
        // A groundplane is the floor; it is solid from the moment it exists.
        self.set_collision(id, true)?;
        Ok(id)
    }

    /// The height rain, snow and lightning are laid over. Only the z axis is
    /// writable; x and y stay at zero because the ceiling follows the viewer.
    pub fn create_skyceiling(
        &mut self,
        name: Option<String>,
        parent: Option<NodeId>,
    ) -> Result<NodeId, SceneError> {
        let data = primitives::build("plane").ok_or(SceneError::MissingComponent)?;
        let id = self.spawn(
            SKYCEILING_KIND,
            Some(name.unwrap_or_else(|| "Skyceiling".to_owned())),
            parent,
            data,
        );
        let entity = self.entity(id)?;
        self.world
            .entity_mut(entity)
            .insert((NodeKind(SKYCEILING_KIND.to_owned()), SkyCeiling::default()));
        self.set_vec_field(
            id,
            VecField::Position,
            Vec3::new(0.0, 0.0, DEFAULT_SKY_CEILING),
        )?;
        self.set_visible(id, false)?;
        self.set_anchored(id, true)?;
        Ok(id)
    }

    /// A marker for the backdrop. The sky's colors remain settings on the
    /// atmosphere; this node is the place in the tree a world's sky hangs from.
    pub fn create_sky(
        &mut self,
        name: Option<String>,
        parent: Option<NodeId>,
    ) -> Result<NodeId, SceneError> {
        let id = self.create_model(Some(name.unwrap_or_else(|| "Sky".to_owned())), parent)?;
        let entity = self.entity(id)?;
        self.world
            .entity_mut(entity)
            .insert(NodeKind(SKY_KIND.to_owned()));
        self.set_vec_field(
            id,
            VecField::Position,
            Vec3::new(0.0, 0.0, DEFAULT_SKY_CEILING),
        )?;
        self.set_visible(id, false)?;
        self.set_anchored(id, true)?;
        Ok(id)
    }

    /// The place an entity with no position of its own comes into the world.
    pub fn create_spawnpoint(
        &mut self,
        name: Option<String>,
        parent: Option<NodeId>,
    ) -> Result<NodeId, SceneError> {
        let id = self.create_model(
            Some(name.unwrap_or_else(|| "Spawnpoint".to_owned())),
            parent,
        )?;
        let entity = self.entity(id)?;
        self.world
            .entity_mut(entity)
            .insert((NodeKind(SPAWNPOINT_KIND.to_owned()), SpawnPoint));
        self.set_anchored(id, true)?;
        Ok(id)
    }

    pub fn is_skyceiling(&self, id: NodeId) -> Result<bool, SceneError> {
        let entity = self.entity(id)?;
        Ok(self.world.get::<SkyCeiling>(entity).is_some())
    }

    pub fn is_spawnpoint(&self, id: NodeId) -> Result<bool, SceneError> {
        let entity = self.entity(id)?;
        Ok(self.world.get::<SpawnPoint>(entity).is_some())
    }

    pub fn skyceiling_warn_if_low(&self, id: NodeId) -> Result<bool, SceneError> {
        let entity = self.entity(id)?;
        Ok(self
            .world
            .get::<SkyCeiling>(entity)
            .map(|ceiling| ceiling.warn_if_low)
            .unwrap_or(true))
    }

    pub fn set_skyceiling_warn_if_low(&mut self, id: NodeId, warn: bool) -> Result<(), SceneError> {
        let entity = self.entity(id)?;
        let Some(mut ceiling) = self.world.get_mut::<SkyCeiling>(entity) else {
            return Err(SceneError::MissingComponent);
        };
        ceiling.warn_if_low = warn;
        Ok(())
    }

    /// Whether this world actually has a ceiling node. A bare scene has no ceiling,
    /// so its weather stays around the eyes as it always did.
    pub fn has_sky_ceiling(&self) -> bool {
        self.node_tree().into_iter().any(|id| {
            self.entity(id)
                .is_ok_and(|entity| self.world.get::<SkyCeiling>(entity).is_some())
        })
    }

    /// The first sky ceiling in the tree, or the default height when the world has
    /// none. Weather is laid over this height rather than over the camera.
    pub fn sky_ceiling_height(&self) -> f32 {
        for id in self.node_tree() {
            let Ok(entity) = self.entity(id) else {
                continue;
            };
            if self.world.get::<SkyCeiling>(entity).is_some() {
                return self
                    .world
                    .get::<Transform>(entity)
                    .map(|transform| transform.position.z)
                    .unwrap_or(DEFAULT_SKY_CEILING);
            }
        }
        DEFAULT_SKY_CEILING
    }

    /// The first spawn point in the tree, if the world has one.
    pub fn spawn_point(&self) -> Option<NodeId> {
        self.node_tree().into_iter().find(|id| {
            self.entity(*id)
                .is_ok_and(|entity| self.world.get::<SpawnPoint>(entity).is_some())
        })
    }

    /// Where an entity with no place of its own appears: the spawn point's world
    /// position, or the flat ground at the origin when the world has none.
    pub fn spawn_position(&self) -> Vec3 {
        self.spawn_point()
            .and_then(|id| self.node_world_position(id).ok())
            .unwrap_or(Vec3::ZERO)
    }

    /// Keeps a sky ceiling directly overhead: x and y cannot be moved, and a low
    /// ceiling prints the warning unless the script turned it off.
    pub(crate) fn constrain_sky_position(&self, id: NodeId, mut value: Vec3) -> Vec3 {
        let entity = match self.entity(id) {
            Ok(entity) => entity,
            Err(_) => return value,
        };
        if let Some(ceiling) = self.world.get::<SkyCeiling>(entity) {
            value.x = 0.0;
            value.y = 0.0;
            if value.z < LOW_SKY_CEILING && ceiling.warn_if_low {
                println!(
                    "[WARNING]: Skyceiling is very low. To turn off warning, add skyceiling.warnIfLow = False."
                );
            }
        }
        value
    }
}

//! Flows between values, so a script can move something over time instead of
//! teleporting it.
//!
//! A tween is a node component, not a Python timer: the core advances it on each
//! step, writes the interpolated value through the same door a script would use,
//! and removes itself when the time is up. That keeps animation deterministic and
//! makes it work for a world object and a pixel overlay element alike.

use bevy_ecs::prelude::Component;
use glam::Vec3;

use crate::node::{NodeId, Scene, SceneError, VecField};

/// How the time through a tween is spent.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Ease {
    /// A straight line from one value to the other.
    Linear,
    /// Slow at both ends, quick in the middle.
    Smooth,
}

impl Ease {
    pub fn from_name(name: &str) -> Option<Self> {
        match name.trim().to_ascii_lowercase().as_str() {
            "linear" | "none" => Some(Self::Linear),
            "smooth" | "ease" | "easeinout" => Some(Self::Smooth),
            _ => None,
        }
    }

    fn weight(self, at: f32) -> f32 {
        match self {
            Self::Linear => at,
            Self::Smooth => at * at * (3.0 - 2.0 * at),
        }
    }
}

/// One value flowing to another. `elapsed` is counted in seconds of game time.
#[derive(Clone, Copy, Component)]
pub(crate) struct Tween {
    pub(crate) field: VecField,
    pub(crate) from: Vec3,
    pub(crate) to: Vec3,
    pub(crate) seconds: f32,
    pub(crate) elapsed: f32,
    pub(crate) ease: Ease,
}

impl Scene {
    /// Starts a value flowing to another over `seconds`. Starting another tween on
    /// the same field replaces the first, beginning from wherever it had got to.
    pub fn animate(
        &mut self,
        id: NodeId,
        field: VecField,
        to: Vec3,
        seconds: f32,
        ease: Ease,
    ) -> Result<(), SceneError> {
        let from = self.vec_field(id, field)?;
        let seconds = if seconds.is_finite() {
            seconds.max(0.0)
        } else {
            0.0
        };
        if seconds == 0.0 {
            return self.set_vec_field(id, field, to);
        }
        let entity = self.entity(id)?;
        let mut tween = Tween {
            field,
            from,
            to,
            seconds,
            elapsed: 0.0,
            ease,
        };
        if let Some(current) = self.world.get::<Tween>(entity)
            && current.field == field
        {
            tween.from = current.from.lerp(
                current.to,
                current
                    .ease
                    .weight((current.elapsed / current.seconds.max(1e-6)).clamp(0.0, 1.0)),
            );
        }
        self.world.entity_mut(entity).insert(tween);
        Ok(())
    }

    /// Cancels a running tween, leaving the node where it currently stands.
    pub fn stop_animation(&mut self, id: NodeId) -> Result<(), SceneError> {
        let entity = self.entity(id)?;
        self.world.entity_mut(entity).remove::<Tween>();
        Ok(())
    }

    /// Advances every tween by one step and writes what it reached.
    pub(crate) fn step_animations(&mut self, dt: f32) {
        let mut finished = Vec::new();
        let mut writes = Vec::new();
        for id in self.node_tree() {
            let Ok(entity) = self.entity(id) else {
                continue;
            };
            let Some(mut tween) = self.world.get_mut::<Tween>(entity).map(|tween| *tween) else {
                continue;
            };
            tween.elapsed += dt;
            let at = (tween.elapsed / tween.seconds).clamp(0.0, 1.0);
            writes.push((
                id,
                tween.field,
                tween.from.lerp(tween.to, tween.ease.weight(at)),
            ));
            if at >= 1.0 {
                finished.push(id);
            } else {
                self.world.entity_mut(entity).insert(tween);
            }
        }
        for (id, field, value) in writes {
            let _ = self.set_vec_field(id, field, value);
        }
        for id in finished {
            let _ = self.stop_animation(id);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::node::VecField;

    #[test]
    fn a_ui_element_flows_to_where_it_was_asked() {
        let mut scene = Scene::new();
        let card = scene.create_ui("square", None, None).unwrap();
        let from = scene.vec_field(card, VecField::Position).unwrap();
        let to = Vec3::new(100.0, 50.0, 0.0);
        scene
            .animate(card, VecField::Position, to, 1.0, Ease::Linear)
            .unwrap();

        scene.step_animations(0.25);
        let half = scene.vec_field(card, VecField::Position).unwrap();
        assert!(half.x > from.x && half.x < to.x, "not teleported: {half}");

        scene.step_animations(0.75);
        assert_eq!(scene.vec_field(card, VecField::Position).unwrap(), to);
        assert!(
            scene
                .world
                .get::<Tween>(scene.entity(card).unwrap())
                .is_none()
        );
    }

    #[test]
    fn a_smooth_tween_starts_and_ends_slowly() {
        let mut scene = Scene::new();
        let card = scene.create_ui("square", None, None).unwrap();
        scene
            .animate(
                card,
                VecField::Scale,
                Vec3::new(10.0, 10.0, 1.0),
                1.0,
                Ease::Smooth,
            )
            .unwrap();

        scene.step_animations(0.1);
        let early = scene.vec_field(card, VecField::Scale).unwrap().x;
        scene.step_animations(0.3);
        let mid = scene.vec_field(card, VecField::Scale).unwrap().x;
        assert!(early < 2.0, "smooth starts slowly: {early}");
        assert!(mid > 3.5, "smooth spends its time in the middle: {mid}");
    }

    #[test]
    fn stopping_an_animation_leaves_the_value_where_it_is() {
        let mut scene = Scene::new();
        let card = scene.create_ui("square", None, None).unwrap();
        scene
            .animate(
                card,
                VecField::Position,
                Vec3::new(200.0, 0.0, 0.0),
                2.0,
                Ease::Linear,
            )
            .unwrap();
        scene.step_animations(0.5);
        let at = scene.vec_field(card, VecField::Position).unwrap();
        scene.stop_animation(card).unwrap();
        scene.step_animations(1.0);
        assert_eq!(scene.vec_field(card, VecField::Position).unwrap(), at);
    }
}

mod animation;
mod atmosphere;
mod building;
mod camera;
mod chess;
mod collision;
mod disaster;
mod draw;
mod duplicate;
mod entity;
mod geometry;
mod input;
mod light;
mod mesh;
mod model;
mod motion;
mod node;
mod particles;
mod physics;
mod player;
mod primitives;
mod procgen;
mod sky;
mod sound;
mod terrain;
mod texture;
mod ui;
mod vehicle;
mod video;
mod world;

pub use animation::Ease;
pub use atmosphere::{
    Atmosphere, DeviceKind, Gpu, Light, LightQuality, LightType, Precipitation, auto_quality,
};
pub use building::{BuildingStyle, KIND as BUILDING_KIND};
pub use camera::{Camera, CameraMode, UP};
pub use chess::{
    ChessBoard, ChessError, Color, Kind as PieceKind, Move as ChessMove, Status as ChessStatus,
    square_index, square_name,
};
pub use collision::CollisionType;
pub use disaster::{Disaster, DisasterKind};
pub use draw::DrawItem;
pub use geometry::{Contact, Solid};
pub use glam::{Mat4, Quat, Vec2, Vec3, Vec4};
pub use input::{FrameInput, Input, KEYS, Key, MouseButton};
pub use light::{KIND as LIGHT_KIND, LampItem, LightShape, MAX_LAMPS};
pub use mesh::{MeshData, MeshHandle};
pub use model::KIND as MODEL_KIND;
pub use motion::{EARTH_GRAVITY_PULL, MASS_PER_CUBIC_METER};
pub use node::{Axis, DEFAULT_COLOR, MAX_ALPHA, NodeId, Scene, SceneError, Transform, VecField};
pub use particles::{
    COLLISION_BUDGET, MAX_PARTICLES, MAX_SPLASH_DROPS, ParticleItem, ParticleShape,
};
pub use physics::MAX_STEP;
pub use player::{PlayerController, PlayerMode};
pub use primitives::KINDS as PRIMITIVE_KINDS;
pub use primitives::UI_KINDS as UI_SHAPE_KINDS;
pub use procgen::{Rng, Seed, fbm2, fbm3, hash, noise2, noise3, salt, scatter};
pub use sky::Sky;
pub use sound::{KIND as SOUND_KIND, SoundNode};
pub use terrain::{Biome, KIND as TERRAIN_KIND, TerrainQuality};
pub use texture::{
    TextureError, TextureQuality, TextureType, flipbook as generate_flipbook,
    flipbook_pixels as flipbook_texture_pixels, generate as generate_texture,
    pixels as texture_pixels, save as save_texture, save_flipbook,
    variations as texture_variations,
};
pub use ui::{UiItem, UiText};
pub use vehicle::{DRIVER_SEAT_KIND, HandlingType, KIND as VEHICLE_KIND, SEAT_KIND};
pub use video::{KIND as VIDEO_KIND, VideoNode};
pub use world::{GROUNDPLANE_KIND, SKY_KIND, SKYCEILING_KIND, SPAWNPOINT_KIND, WORLD_KIND};

/// A packed skin written to the temporary directory, for tests that only care that a
/// scene remembers a path. A skin has to be a real file now that the scene checks one.
#[cfg(test)]
pub(crate) fn test_skin(name: &str) -> String {
    let path = std::env::temp_dir().join(format!("carbine-{name}.ktx2"));
    let white = vec![255u8; 4 * 4 * 4];
    std::fs::write(&path, carbine_ktx::pack(4, 4, &white, true).unwrap()).unwrap();
    path.to_str().unwrap().to_owned()
}

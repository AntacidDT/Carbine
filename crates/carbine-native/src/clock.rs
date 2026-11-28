//! `carbine.clock` — frame timing with a mode the script chooses.
//!
//! Variable is the old wall-clock step, fixed spends whole ticks from an
//! accumulator, and manual leaves stepping entirely to `carbine.step()`.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

#[pyclass(frozen, module = "carbine", name = "Clock")]
pub struct PyClock;

impl PyClock {
    pub(crate) fn new() -> Self {
        Self
    }
}

#[pymethods]
impl PyClock {
    /// `variable` (default), `fixed` or `manual`.
    #[getter]
    fn mode(&self) -> &'static str {
        crate::clock_mode().name()
    }

    #[setter]
    fn set_mode(&self, name: &str) -> PyResult<()> {
        let mode = crate::ClockMode::from_name(name)
            .ok_or_else(|| PyValueError::new_err("mode is variable, fixed or manual"))?;
        crate::set_clock_mode(mode);
        Ok(())
    }

    /// Ticks per simulated second in fixed mode, like Minecraft's 20 TPS.
    /// Default 60. The old `fixedStep` is 1 / tickRate.
    #[getter(tickRate)]
    fn tick_rate(&self) -> f32 {
        1.0 / crate::clock_fixed_step()
    }

    #[setter(tickRate)]
    fn set_tick_rate(&self, rate: f32) -> PyResult<()> {
        if !rate.is_finite() || rate <= 0.0 {
            return Err(PyValueError::new_err("a tick rate must be positive"));
        }
        crate::set_clock_fixed_step(1.0 / rate);
        Ok(())
    }

    /// Seconds per tick in fixed mode. Default 1/60.
    #[getter(fixedStep)]
    fn fixed_step(&self) -> f64 {
        crate::clock_fixed_step() as f64
    }

    #[setter(fixedStep)]
    fn set_fixed_step(&self, seconds: f64) -> PyResult<()> {
        if !seconds.is_finite() || seconds <= 0.0 {
            return Err(PyValueError::new_err("a fixed step must be positive"));
        }
        crate::set_clock_fixed_step(seconds as f32);
        Ok(())
    }

    /// How many fixed ticks one frame may catch up. Default 5.
    #[getter(maxCatchUp)]
    fn max_catch_up(&self) -> u32 {
        crate::clock_max_catch_up()
    }

    #[setter(maxCatchUp)]
    fn set_max_catch_up(&self, count: u32) -> PyResult<()> {
        if count == 0 {
            return Err(PyValueError::new_err("catch-up must be at least one tick"));
        }
        crate::set_clock_max_catch_up(count);
        Ok(())
    }

    /// How many missed ticks one frame may run. The old name was `maxCatchUp`.
    #[getter(maxStepsPerFrame)]
    fn max_steps_per_frame(&self) -> u32 {
        crate::clock_max_catch_up()
    }

    #[setter(maxStepsPerFrame)]
    fn set_max_steps_per_frame(&self, count: u32) -> PyResult<()> {
        if count == 0 {
            return Err(PyValueError::new_err(
                "at least one step per frame is needed",
            ));
        }
        crate::set_clock_max_catch_up(count);
        Ok(())
    }

    /// Simulated seconds, counted only by steps actually taken.
    #[getter]
    fn elapsed(&self) -> f64 {
        crate::clock_elapsed()
    }

    #[getter(tickCount)]
    fn tick_count(&self) -> u64 {
        crate::clock_tick_count()
    }

    /// Fraction of the way to the next fixed tick, for interpolation.
    #[getter]
    fn alpha(&self) -> f32 {
        crate::clock_alpha()
    }

    /// How far we are between two fixed ticks, for smooth drawing. Old name: `alpha`.
    #[getter(betweenTicks)]
    fn between_ticks(&self) -> f32 {
        crate::clock_alpha()
    }

    /// Last frame's wall seconds.
    #[getter]
    fn dt(&self) -> f32 {
        crate::dt()
    }

    #[getter]
    fn fps(&self) -> f64 {
        crate::fps()
    }

    /// Hands stepping entirely to `carbine.step()`.
    fn manual(&self) {
        crate::set_clock_mode(crate::ClockMode::Manual);
    }

    /// Clears the clock's frame state without changing its mode.
    fn reset(&self) {
        crate::reset_clock();
    }

    fn __repr__(&self) -> String {
        format!(
            "<Clock {} at {:.3}s, {} ticks>",
            self.mode(),
            self.elapsed(),
            self.tick_count()
        )
    }
}

/// The clock register, `carbine.clock`.
#[pyfunction]
pub(crate) fn clock() -> PyClock {
    PyClock::new()
}

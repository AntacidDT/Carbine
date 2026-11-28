//! `carbine.actions` — names a player can bind to raw keys and mouse buttons.
//!
//! Raw `carbine.key()` stays as it was. This is an optional layer over it: a script
//! that never binds an action sees no difference, and one that does can rebind the
//! same action to several keys, group bindings into contexts, and ask for edges
//! and axes rather than hardware names.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::{Duration, Instant};

use carbine_core::{Key, MouseButton};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyList, PyTuple};

use crate::with_scene;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Source {
    Key(Key),
    Button(MouseButton),
}

impl Source {
    fn from_name(name: &str) -> Option<Self> {
        let written = name.trim().to_ascii_lowercase();
        if let Some(button) = written.strip_prefix("mouse.") {
            return MouseButton::from_name(button).map(Self::Button);
        }
        Key::from_name(&written).map(Self::Key)
    }

    fn name(self) -> String {
        match self {
            Self::Key(key) => key.name().to_owned(),
            Self::Button(button) => format!("mouse.{}", button.name()),
        }
    }
}

struct ActionTable {
    bindings: HashMap<(String, String), Vec<Source>>,
    axes: HashMap<(String, String), (Source, Source)>,
    contexts: Vec<String>,
    last_press: HashMap<String, Instant>,
}

impl ActionTable {
    fn new() -> Self {
        Self {
            bindings: HashMap::new(),
            axes: HashMap::new(),
            contexts: vec!["game".to_owned()],
            last_press: HashMap::new(),
        }
    }

    fn context(&self) -> &str {
        self.contexts.last().map(String::as_str).unwrap_or("game")
    }

    fn binding(&self, action: &str) -> Option<&Vec<Source>> {
        self.contexts
            .iter()
            .rev()
            .find_map(|context| self.bindings.get(&(context.clone(), action.to_owned())))
    }

    fn axis(&self, action: &str) -> Option<&(Source, Source)> {
        self.contexts
            .iter()
            .rev()
            .find_map(|context| self.axes.get(&(context.clone(), action.to_owned())))
    }
}

fn names(value: &Bound<'_, PyAny>) -> PyResult<Vec<String>> {
    if let Ok(text) = value.extract::<String>() {
        return Ok(vec![text]);
    }
    if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
        return value.extract::<Vec<String>>();
    }
    Err(PyValueError::new_err(
        "bind takes a key name or a list of names",
    ))
}

fn source(name: &str) -> PyResult<Source> {
    Source::from_name(name)
        .ok_or_else(|| PyValueError::new_err(format!("\"{name}\" is not a key or mouse button")))
}

fn held(source: Source) -> PyResult<bool> {
    with_scene(|scene| {
        Ok(match source {
            Source::Key(key) => scene.input().key(key),
            Source::Button(button) => scene.input().button(button),
        })
    })
}

fn edge(source: Source, pressed: bool) -> PyResult<bool> {
    with_scene(|scene| {
        Ok(match source {
            Source::Key(key) => {
                if pressed {
                    scene.input().pressed(key)
                } else {
                    scene.input().released(key)
                }
            }
            Source::Button(button) => {
                if pressed {
                    scene.input().button_pressed(button)
                } else {
                    scene.input().button_released(button)
                }
            }
        })
    })
}

fn sources_for(table: &ActionTable, action: &str) -> Vec<Source> {
    table.binding(action).cloned().unwrap_or_default()
}

fn axis_for(table: &ActionTable, action: &str) -> Option<(Source, Source)> {
    table.axis(action).copied()
}

fn is_down(sources: Vec<Source>) -> PyResult<bool> {
    for source in sources {
        if held(source)? {
            return Ok(true);
        }
    }
    Ok(false)
}

fn was_pressed(
    sources: Vec<Source>,
    action: &str,
    table: &Arc<std::sync::Mutex<ActionTable>>,
) -> PyResult<bool> {
    for source in &sources {
        if edge(*source, true)? {
            table
                .lock()
                .unwrap()
                .last_press
                .insert(action.to_owned(), Instant::now());
            return Ok(true);
        }
    }
    Ok(false)
}

fn was_released(sources: Vec<Source>) -> PyResult<bool> {
    for source in sources {
        if edge(source, false)? {
            return Ok(true);
        }
    }
    Ok(false)
}

fn axis_value(axis: Option<(Source, Source)>) -> PyResult<i8> {
    let Some((negative, positive)) = axis else {
        return Ok(0);
    };
    let low = held(negative)?;
    let high = held(positive)?;
    Ok(i8::from(high) - i8::from(low))
}

/// One named action. The handle is a live view of the binding in the register.
#[pyclass(frozen, module = "carbine", name = "Action")]
#[derive(Clone)]
pub struct PyAction {
    table: Arc<std::sync::Mutex<ActionTable>>,
    name: String,
    context: String,
}

#[pymethods]
impl PyAction {
    #[getter]
    fn name(&self) -> &str {
        &self.name
    }

    /// The raw keys or buttons bound to this action, as one name or a list.
    #[getter]
    fn keybind(&self) -> Py<PyAny> {
        Python::attach(|py| {
            let table = self.table.lock().unwrap();
            let names: Vec<String> = table
                .bindings
                .get(&(self.context.clone(), self.name.clone()))
                .map(|sources| sources.iter().map(|source| source.name()).collect())
                .unwrap_or_default();
            if names.len() == 1 {
                names[0].clone().into_pyobject(py).unwrap().unbind().into()
            } else {
                PyList::new(py, names).unwrap().into_any().unbind()
            }
        })
    }

    #[setter]
    fn set_keybind(&self, keys: Bound<'_, PyAny>) -> PyResult<()> {
        let sources = names(&keys)?
            .into_iter()
            .map(|name| source(&name))
            .collect::<PyResult<Vec<_>>>()?;
        let mut table = self.table.lock().unwrap();
        table
            .bindings
            .insert((self.context.clone(), self.name.clone()), sources);
        Ok(())
    }

    /// Which context this action belongs to.
    #[getter]
    fn context(&self) -> &str {
        &self.context
    }

    fn down(&self) -> PyResult<bool> {
        let sources = sources_for(&self.table.lock().unwrap(), &self.name);
        is_down(sources)
    }

    fn pressed(&self) -> PyResult<bool> {
        let sources = sources_for(&self.table.lock().unwrap(), &self.name);
        was_pressed(sources, &self.name, &self.table)
    }

    fn released(&self) -> PyResult<bool> {
        let sources = sources_for(&self.table.lock().unwrap(), &self.name);
        was_released(sources)
    }

    /// A press still usable inside `seconds`.
    #[pyo3(signature = (seconds=0.15))]
    fn buffered(&self, seconds: f64) -> bool {
        let table = self.table.lock().unwrap();
        table
            .last_press
            .get(&self.name)
            .is_some_and(|at| at.elapsed() <= Duration::from_secs_f64(seconds.max(0.0)))
    }

    /// For an axis action, -1, 0 or 1.
    fn value(&self) -> PyResult<i8> {
        let axis = axis_for(&self.table.lock().unwrap(), &self.name);
        axis_value(axis)
    }

    fn __repr__(&self) -> String {
        format!("<Action {} in {}>", self.name, self.context)
    }
}

/// The actions register, `carbine.actions`.
#[pyclass(frozen, module = "carbine", name = "Actions")]
pub struct PyActions {
    table: Arc<std::sync::Mutex<ActionTable>>,
}

impl PyActions {
    pub(crate) fn create() -> Self {
        Self {
            table: Arc::new(std::sync::Mutex::new(ActionTable::new())),
        }
    }
}

#[pymethods]
impl PyActions {
    /// Makes a named action in the current context and returns its handle.
    #[allow(clippy::wrong_self_convention, clippy::new_ret_no_self)]
    fn new(&self, name: String) -> PyAction {
        let mut table = self.table.lock().unwrap();
        let context = table.context().to_owned();
        table
            .bindings
            .entry((context.clone(), name.clone()))
            .or_default();
        PyAction {
            table: self.table.clone(),
            name,
            context,
        }
    }

    /// Finds an action by name in any active context.
    fn get(&self, name: &str) -> Option<PyAction> {
        let table = self.table.lock().unwrap();
        for context in table.contexts.iter().rev() {
            let key = (context.clone(), name.to_owned());
            if table.bindings.contains_key(&key) || table.axes.contains_key(&key) {
                return Some(PyAction {
                    table: self.table.clone(),
                    name: name.to_owned(),
                    context: context.clone(),
                });
            }
        }
        None
    }

    /// Removes a named action, including its axis if it has one.
    fn remove(&self, name: &str) -> bool {
        let mut table = self.table.lock().unwrap();
        let mut found = false;
        for context in table.contexts.clone() {
            let key = (context, name.to_owned());
            found |= table.bindings.remove(&key).is_some();
            found |= table.axes.remove(&key).is_some();
        }
        found
    }

    /// Binds an action to one key/button or a list of them in the current context.
    #[pyo3(signature = (action, keys))]
    fn bind(&self, action: String, keys: Bound<'_, PyAny>) -> PyResult<()> {
        let sources = names(&keys)?
            .into_iter()
            .map(|name| source(&name))
            .collect::<PyResult<Vec<_>>>()?;
        let mut table = self.table.lock().unwrap();
        let key = (table.context().to_owned(), action);
        table.bindings.insert(key, sources);
        Ok(())
    }

    /// Binds an axis to a negative and a positive key: `-1`, `0` or `1`.
    fn axis(&self, action: String, negative: &str, positive: &str) -> PyResult<()> {
        let pair = (source(negative)?, source(positive)?);
        let mut table = self.table.lock().unwrap();
        let key = (table.context().to_owned(), action);
        table.axes.insert(key, pair);
        Ok(())
    }

    /// Forgets one action, or every action in this context when named `None`.
    #[pyo3(signature = (action=None))]
    fn unbind(&self, action: Option<String>) {
        let mut table = self.table.lock().unwrap();
        let context = table.context().to_owned();
        match action {
            Some(action) => {
                table.bindings.remove(&(context.clone(), action.clone()));
                table.axes.remove(&(context, action));
            }
            None => {
                table.bindings.retain(|(at, _), _| at != &context);
                table.axes.retain(|(at, _), _| at != &context);
            }
        }
    }

    /// Selects a named set of bindings; `game` is where scripts start.
    #[pyo3(name = "pushContext")]
    fn push_context(&self, name: String) {
        self.table.lock().unwrap().contexts.push(name);
    }

    #[pyo3(name = "popContext")]
    fn pop_context(&self) -> PyResult<String> {
        let mut table = self.table.lock().unwrap();
        if table.contexts.len() == 1 {
            return Err(PyValueError::new_err("the game context cannot be popped"));
        }
        Ok(table.contexts.pop().unwrap_or_else(|| "game".to_owned()))
    }

    /// The context stack, lowest first.
    #[getter]
    fn contexts(&self) -> Vec<String> {
        self.table.lock().unwrap().contexts.clone()
    }

    /// The bindings in every context, as action names to raw names.
    fn bindings(&self) -> HashMap<String, Vec<String>> {
        let table = self.table.lock().unwrap();
        let mut out: HashMap<String, Vec<String>> = HashMap::new();
        for ((context, action), sources) in &table.bindings {
            if table.contexts.contains(context) {
                out.entry(action.clone())
                    .or_default()
                    .extend(sources.iter().map(|source| source.name()));
            }
        }
        for ((context, action), (low, high)) in &table.axes {
            if table.contexts.contains(context) {
                out.entry(action.clone())
                    .or_default()
                    .extend([low.name(), high.name()]);
            }
        }
        out
    }

    /// Whether any key bound to the action is held.
    fn down(&self, action: &str) -> PyResult<bool> {
        let sources = {
            let table = self.table.lock().unwrap();
            table.binding(action).cloned().unwrap_or_default()
        };
        for source in sources {
            if held(source)? {
                return Ok(true);
            }
        }
        Ok(false)
    }

    /// Whether a bound key came down this frame. A press is remembered briefly so
    /// a fast tap is available to buffered() even if this frame missed it.
    fn pressed(&self, action: &str) -> PyResult<bool> {
        let sources = {
            let table = self.table.lock().unwrap();
            table.binding(action).cloned().unwrap_or_default()
        };
        for source in &sources {
            if edge(*source, true)? {
                self.table
                    .lock()
                    .unwrap()
                    .last_press
                    .insert(action.to_owned(), Instant::now());
                return Ok(true);
            }
        }
        Ok(false)
    }

    fn released(&self, action: &str) -> PyResult<bool> {
        let sources = {
            let table = self.table.lock().unwrap();
            table.binding(action).cloned().unwrap_or_default()
        };
        for source in sources {
            if edge(source, false)? {
                return Ok(true);
            }
        }
        Ok(false)
    }

    /// A press still usable inside `seconds`, which smooths over frame spikes.
    #[pyo3(signature = (action, seconds=0.15))]
    fn buffered(&self, action: &str, seconds: f64) -> bool {
        let table = self.table.lock().unwrap();
        table
            .last_press
            .get(action)
            .is_some_and(|at| at.elapsed() <= Duration::from_secs_f64(seconds.max(0.0)))
    }

    /// An axis' value: -1 for the negative key, +1 for the positive, else 0.
    fn value(&self, action: &str) -> PyResult<i8> {
        let axis = {
            let table = self.table.lock().unwrap();
            table.axis(action).copied()
        };
        let Some((negative, positive)) = axis else {
            return Ok(0);
        };
        let low = held(negative)?;
        let high = held(positive)?;
        Ok(i8::from(high) - i8::from(low))
    }

    /// Drops every binding and remembered press.
    fn clear(&self) {
        *self.table.lock().unwrap() = ActionTable::new();
    }

    fn __repr__(&self) -> String {
        let table = self.table.lock().unwrap();
        format!(
            "<Actions {} bindings, context {}>",
            table.bindings.len(),
            table.context()
        )
    }
}

/// The actions register, `carbine.actions`.
#[pyfunction]
pub(crate) fn actions() -> PyActions {
    PyActions::create()
}

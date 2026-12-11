use std::{
    collections::VecDeque,
    fmt,
    future::Future,
    sync::{Arc, Mutex, MutexGuard, PoisonError},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use anyhow::{Context, Result, bail};
use rmcp::schemars::{self, JsonSchema};
use serde::Serialize;
use serde_json::Value;
use tokio::time::timeout;
use uuid::Uuid;

const MAX_OPERATIONS: usize = 32;

#[derive(Clone, Debug, Default)]
pub(crate) struct Operations(Arc<Mutex<VecDeque<Operation>>>);

#[derive(Clone, Copy, Debug, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(crate) enum State {
    Running,
    Succeeded,
    Failed,
    Unknown,
}

#[derive(Clone, Debug, Serialize, JsonSchema)]
pub(crate) struct OperationSummary {
    pub(crate) operation_id: String,
    command: String,
    freecad_pid: u32,
    started_at_unix_ms: u64,
    state: State,
}

#[derive(Clone, Debug, Serialize, JsonSchema)]
pub(crate) struct Operation {
    #[serde(flatten)]
    summary: OperationSummary,
    result: Option<Value>,
    error: Option<String>,
}

pub(super) enum Outcome {
    Succeeded(Value),
    ScriptFailed(Value),
    Failed(String),
    Unknown(String),
}

#[derive(Debug)]
pub(crate) struct OperationPending(pub(crate) String);

impl fmt::Display for OperationPending {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            out,
            "FreeCAD has not returned yet. Call inspect_operation with operation_id {} before retrying.",
            self.0
        )
    }
}

impl std::error::Error for OperationPending {}

impl Operations {
    fn entries(&self) -> MutexGuard<'_, VecDeque<Operation>> {
        self.0.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn start(&self, command: String, freecad_pid: u32) -> Result<String> {
        let mut operations = self.entries();
        if operations.len() >= MAX_OPERATIONS {
            let Some(index) = operations
                .iter()
                .position(|op| op.summary.state != State::Running)
            else {
                bail!("Too many pending FreeCAD operations. Inspect them before retrying.");
            };
            operations.remove(index);
        }
        let id = Uuid::new_v4().simple().to_string();
        let started_at_unix_ms = SystemTime::now()
            .duration_since(UNIX_EPOCH)?
            .as_millis()
            .try_into()?;
        operations.push_back(Operation {
            summary: OperationSummary {
                operation_id: id.clone(),
                command,
                freecad_pid,
                started_at_unix_ms,
                state: State::Running,
            },
            result: None,
            error: None,
        });
        Ok(id)
    }

    pub(crate) fn recent(&self, limit: usize) -> Vec<OperationSummary> {
        self.entries()
            .iter()
            .rev()
            .take(limit)
            .map(|op| op.summary.clone())
            .collect()
    }

    pub(crate) fn inspect(&self, id: &str) -> Result<Operation> {
        self.entries()
            .iter()
            .find(|op| op.summary.operation_id == id)
            .cloned()
            .context("This operation ID is not in the current Cadela server's recent history.")
    }

    fn finish(&self, id: &str, outcome: Outcome) -> Result<Value> {
        let mut operations = self.entries();
        let op = operations
            .iter_mut()
            .find(|op| op.summary.operation_id == id)
            .context("FreeCAD operation disappeared before completion")?;
        match outcome {
            Outcome::Succeeded(value) => {
                op.summary.state = State::Succeeded;
                op.result = Some(value.clone());
                Ok(value)
            }
            Outcome::ScriptFailed(value) => {
                op.summary.state = State::Failed;
                op.error = value["error"].as_str().map(str::to_owned);
                op.result = Some(value.clone());
                Ok(value)
            }
            Outcome::Failed(error) => {
                op.summary.state = State::Failed;
                op.error = Some(error.clone());
                bail!("{error}")
            }
            Outcome::Unknown(error) => {
                op.summary.state = State::Unknown;
                op.error = Some(error.clone());
                bail!(
                    "FreeCAD operation {id} has an unknown outcome: {error}. Inspect the document before retrying."
                );
            }
        }
    }

    pub(super) async fn observe(
        &self,
        command: String,
        pid: u32,
        wait: Duration,
        exchange: impl Future<Output = Outcome> + Send + 'static,
    ) -> Result<Value> {
        let id = self.start(command, pid)?;
        let journal = self.clone();
        let task_id = id.clone();
        let mut task = tokio::spawn(async move {
            let outcome = timeout(Duration::from_secs(900), exchange)
                .await
                .unwrap_or_else(|_| {
                    Outcome::Unknown(
                        "no response was received within the observation window".into(),
                    )
                });
            journal.finish(&task_id, outcome)
        });
        if wait.is_zero() {
            return Err(OperationPending(id).into());
        }
        match timeout(wait, &mut task).await {
            Ok(result) => result.context("FreeCAD operation watcher stopped")?,
            Err(_) => Err(OperationPending(id).into()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn detaches_on_timeout_and_recovers_the_actual_reply() {
        let operations = Operations::default();
        let (send, receive) = tokio::sync::oneshot::channel();
        let error = operations
            .observe("example".into(), 42, Duration::from_millis(5), async {
                let _ = receive.await;
                Outcome::Succeeded(serde_json::json!({"object_id": "Box"}))
            })
            .await
            .unwrap_err();
        let id = &error.downcast_ref::<OperationPending>().unwrap().0;
        assert_eq!(
            operations.inspect(id).unwrap().summary.state,
            State::Running
        );
        send.send(()).unwrap();
        let operation = completed(&operations, id).await;
        assert_eq!(operation.summary.state, State::Succeeded);
        assert_eq!(operation.result.unwrap()["object_id"], "Box");
    }

    #[tokio::test]
    async fn cancelling_the_caller_does_not_cancel_freecad_work() {
        let operations = Operations::default();
        let foreground = operations.clone();
        let (ready, submitted) = tokio::sync::oneshot::channel();
        let (release, finish) = tokio::sync::oneshot::channel();
        let caller = tokio::spawn(async move {
            foreground
                .observe("example".into(), 42, Duration::from_secs(5), async move {
                    let _ = ready.send(());
                    let _ = finish.await;
                    Outcome::Succeeded(serde_json::json!({"done": true}))
                })
                .await
        });
        submitted.await.unwrap();
        caller.abort();
        assert!(caller.await.unwrap_err().is_cancelled());
        let recent = operations.recent(1);
        assert_eq!(recent[0].state, State::Running);
        release.send(()).unwrap();
        let operation = completed(&operations, &recent[0].operation_id).await;
        assert_eq!(operation.result.unwrap()["done"], true);
    }

    async fn completed(operations: &Operations, id: &str) -> Operation {
        timeout(Duration::from_secs(2), async {
            loop {
                let operation = operations.inspect(id).unwrap();
                if operation.summary.state != State::Running {
                    break operation;
                }
                tokio::task::yield_now().await;
            }
        })
        .await
        .unwrap()
    }
}

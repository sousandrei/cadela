use std::{fs, path::Path, time::Duration};

use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use tokio::{
    io::{AsyncBufReadExt, AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt, BufReader},
    time::timeout,
};

const PROTOCOL: u8 = 1;
const MAX_REPLY: u64 = 4096;

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Command {
    Ping,
    Close,
}

#[derive(Serialize)]
struct Request {
    protocol: u8,
    command: Command,
}

#[derive(Deserialize, Serialize)]
pub(crate) struct Session {
    protocol: u8,
    pub(crate) pid: u32,
    pub(crate) version: String,
}

#[derive(Deserialize)]
struct Record {
    address: String,
    generation: String,
}

pub(crate) struct Connection {
    pub(crate) session: Session,
    address: String,
}

impl Connection {
    pub(crate) async fn request(&self, command: Command) -> Result<Session> {
        request(&self.address, self.session.pid, command).await
    }
}

pub(crate) async fn connections(runtime: &Path, generation: &str) -> Result<Vec<Connection>> {
    let entries = match fs::read_dir(runtime) {
        Ok(entries) => entries,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => return Err(error.into()),
    };
    let mut connections = Vec::new();
    for entry in entries {
        let entry = entry?;
        let name = entry.file_name();
        let Some(pid) = name
            .to_str()
            .and_then(|name| name.strip_prefix("session-")?.strip_suffix(".json"))
            .and_then(|pid| pid.parse().ok())
        else {
            continue;
        };
        let Ok(raw) = fs::read(entry.path()) else {
            continue;
        };
        let Ok(record) = serde_json::from_slice::<Record>(&raw) else {
            continue;
        };
        if record.generation != generation {
            continue;
        }
        if let Ok(session) = request(&record.address, pid, Command::Ping).await {
            connections.push(Connection {
                session,
                address: record.address,
            });
        }
    }
    Ok(connections)
}

async fn request(address: &str, pid: u32, command: Command) -> Result<Session> {
    timeout(Duration::from_secs(2), exchange(address, pid, command))
        .await
        .context("FreeCAD bridge did not respond")?
}

async fn exchange(address: &str, pid: u32, command: Command) -> Result<Session> {
    let mut stream = connect(address)
        .await
        .context("Could not connect to the FreeCAD bridge")?;
    let mut request = serde_json::to_vec(&Request {
        protocol: PROTOCOL,
        command,
    })?;
    request.push(b'\n');
    stream.write_all(&request).await?;
    let mut line = Vec::new();
    BufReader::new(stream.take(MAX_REPLY))
        .read_until(b'\n', &mut line)
        .await?;
    ensure!(line.ends_with(b"\n"), "Incomplete FreeCAD bridge reply");
    let session: Session = serde_json::from_slice(&line)?;
    ensure!(
        session.protocol == PROTOCOL && session.pid == pid,
        "Unexpected FreeCAD bridge identity or protocol version"
    );
    Ok(session)
}

#[cfg(windows)]
async fn connect(address: &str) -> Result<impl AsyncRead + AsyncWrite + Unpin> {
    let id = address
        .strip_prefix(r"\\.\pipe\cadela-")
        .context("Invalid Cadela named pipe")?;
    ensure!(
        id.len() == 32 && id.bytes().all(|byte| byte.is_ascii_hexdigit()),
        "Invalid Cadela named pipe"
    );
    Ok(tokio::net::windows::named_pipe::ClientOptions::new().open(address)?)
}

#[cfg(unix)]
async fn connect(address: &str) -> Result<impl AsyncRead + AsyncWrite + Unpin> {
    let path = Path::new(address);
    ensure!(
        path.file_name().is_some_and(|name| name == "bridge")
            && path
                .parent()
                .and_then(Path::file_name)
                .is_some_and(|name| name.to_string_lossy().starts_with("cadela-"))
            && path.parent().and_then(Path::parent) == Some(Path::new("/tmp")),
        "Invalid Cadela Unix socket"
    );
    Ok(tokio::net::UnixStream::connect(path).await?)
}

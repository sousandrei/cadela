use std::error::Error;

use rmcp::{
    ServerHandler, ServiceExt,
    model::{Implementation, ServerConfig},
    transport::stdio,
};

struct CadelaServer;

impl ServerHandler for CadelaServer {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::default()
            .with_server_info(Implementation::new("cadela", env!("CARGO_PKG_VERSION")))
    }
}

pub(crate) async fn serve_stdio() -> Result<(), Box<dyn Error + Send + Sync>> {
    CadelaServer.serve(stdio()).await?.waiting().await?;
    Ok(())
}

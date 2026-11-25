use std::path::{Path, PathBuf};

/// Contrato canônico de persistência do aplicativo derivado.
pub const CURRENT_LOCAL_DATA_DIR: &str = "EscrituraSync";
pub const CURRENT_SQLITE_DATABASE_FILE_NAME: &str = "escritura-sync.db";

/// Aliases legados parametrizados pela skill durante a derivação.
/// Estes caminhos são somente origens de migração e nunca o destino atual.
pub const LEGACY_LOCAL_DATA_DIRS: &[&str] = &[];
pub const LEGACY_SQLITE_DATABASE_FILE_NAMES: &[&str] = &[];

/// Tabelas genéricas cujas contagens devem permanecer iguais durante a cópia.
pub const CRITICAL_MIGRATION_TABLES: &[&str] = &[
    "usuarios",
    "empresas",
    "departamentos",
    "funcoes",
    "centro_custos",
    "clientes",
    "fornecedores",
    "produtos",
];

pub fn sqlite_database_path(data_dir: &Path) -> PathBuf {
    data_dir.join(CURRENT_SQLITE_DATABASE_FILE_NAME)
}

pub fn legacy_database_candidates_in(data_dir: &Path) -> Vec<PathBuf> {
    LEGACY_SQLITE_DATABASE_FILE_NAMES
        .iter()
        .map(|name| data_dir.join(name))
        .collect()
}

pub fn known_legacy_database_candidates(base_dir: &Path) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    for slug in LEGACY_LOCAL_DATA_DIRS {
        candidates.extend(legacy_database_candidates_in(&base_dir.join(slug)));
    }
    candidates
}

#[path = "sync/legacy_accounts.rs"]
pub(crate) mod legacy_accounts;

pub(crate) fn sync_data_dir() -> anyhow::Result<PathBuf> {
    let path = match std::env::var_os("ESCRITURA_SYNC_DATA_DIR") {
        Some(value) => PathBuf::from(value),
        None => dirs::data_local_dir()
            .ok_or_else(|| anyhow::anyhow!("Pasta do usuário indisponível"))?
            .join(CURRENT_LOCAL_DATA_DIR),
    };
    anyhow::ensure!(path.is_absolute(), "O perfil local exige caminho absoluto");
    Ok(path)
}

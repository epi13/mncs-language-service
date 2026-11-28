//! Authoritative analysis and identity-bound snapshots.
//!
//! One [`DocumentAnalysis`] is an immutable snapshot binding a document's
//! exact source state (identified by its authoritative `SourceEnvelope`
//! identity) to the artifacts produced by the `mncs-language` frontend for
//! that state. Snapshots are never mutated; a changed document simply gets a
//! new snapshot, making "is this result current?" answerable by fingerprint
//! comparison instead of bookkeeping.

use mncs_compiler::{ExecutionSourceMap, ModuleResolution, SourceFrontEndResult, TestInventory};
use mncs_model::Program;
use mncs_syntax::{
    AbstractSyntaxTree, ConcreteSyntaxTree, LexedDocument, SourceDiagnostic, SourceEnvelope,
};

use crate::coords::PositionMap;
use crate::indexes::SymbolIndex;

/// Frontend products used by resident queries. The compiler can release
/// validation, binding, and verification intermediates after publication.
#[derive(Debug)]
pub struct ResidentFrontend {
    pub envelope: SourceEnvelope,
    pub lexical: LexedDocument,
    pub cst: ConcreteSyntaxTree,
    pub ast: Option<AbstractSyntaxTree>,
    pub program: Option<Program>,
    pub module_resolutions: Vec<ModuleResolution>,
    pub diagnostics: Vec<SourceDiagnostic>,
    pub test_inventory: Option<TestInventory>,
    pub execution_source_map: Option<ExecutionSourceMap>,
    valid: bool,
}

impl ResidentFrontend {
    fn new(front_end: SourceFrontEndResult) -> Self {
        let valid = front_end.is_valid();
        Self {
            envelope: front_end.envelope,
            lexical: front_end.lexical,
            cst: front_end.cst,
            ast: front_end.ast,
            program: front_end.program,
            module_resolutions: front_end.module_resolutions,
            diagnostics: front_end.diagnostics,
            test_inventory: front_end.test_inventory,
            execution_source_map: front_end.execution_source_map,
            valid,
        }
    }
}

/// Immutable analysis snapshot for one exact document state.
#[derive(Debug)]
pub struct DocumentAnalysis {
    pub uri: String,
    /// Authoritative `mncs:source:artifact:...` identity of the analyzed text.
    pub source_identity: String,
    /// Workspace generation at which this snapshot was produced.
    pub generation: u64,
    /// Source profile declared by the analyzed header.
    pub language_profile: String,
    /// Authoritative frontend artifacts for exactly this source state.
    pub front_end: ResidentFrontend,
    pub positions: PositionMap,
    pub symbols: SymbolIndex,
    /// Direct `use` dependencies and their identities at analysis time.
    /// Empty for self-contained documents.
    pub dependencies: crate::modules::DependencyFingerprints,
}

impl DocumentAnalysis {
    pub fn analyze(uri: &str, envelope: SourceEnvelope, generation: u64) -> Self {
        let null = mncs_compiler::NullResolver;
        Self::analyze_without_store(uri, envelope, generation, &null)
    }

    /// Analyzes without store-backed dependency tracking (null resolution).
    fn analyze_without_store(
        uri: &str,
        envelope: SourceEnvelope,
        generation: u64,
        resolver: &dyn mncs_compiler::ModuleResolver,
    ) -> Self {
        let front_end =
            mncs_compiler::ReferenceCompiler::default().front_end_with_resolver(envelope, resolver);
        Self::from_frontend(uri, generation, front_end, Default::default())
    }

    /// Retain the dependency identities the authoritative frontend consumed.
    pub fn analyze_with_resolver(
        uri: &str,
        envelope: SourceEnvelope,
        generation: u64,
        store: &crate::document::DocumentStore,
        resolver: &dyn mncs_compiler::ModuleResolver,
    ) -> Self {
        let front_end =
            mncs_compiler::ReferenceCompiler::default().front_end_with_resolver(envelope, resolver);
        let dependencies = crate::modules::DependencyFingerprints::from_consumed(
            store,
            &front_end.envelope.text,
            &front_end.module_resolutions,
        );
        Self::from_frontend(uri, generation, front_end, dependencies)
    }

    fn from_frontend(
        uri: &str,
        generation: u64,
        front_end: SourceFrontEndResult,
        dependencies: crate::modules::DependencyFingerprints,
    ) -> Self {
        let positions = PositionMap::new(&front_end.envelope.text);
        let symbols = SymbolIndex::build(&front_end);
        Self {
            uri: uri.to_owned(),
            source_identity: front_end.envelope.identity.clone(),
            generation,
            language_profile: front_end.envelope.language_version.clone(),
            front_end: ResidentFrontend::new(front_end),
            positions,
            symbols,
            dependencies,
        }
    }

    /// The analyzed text (retained by the envelope).
    pub fn text(&self) -> &str {
        &self.front_end.envelope.text
    }

    /// Whether the authoritative frontend accepted the program.
    pub fn valid(&self) -> bool {
        self.front_end.valid
    }

    /// All authoritative diagnostics for this snapshot.
    pub fn diagnostics(&self) -> &[SourceDiagnostic] {
        &self.front_end.diagnostics
    }
}

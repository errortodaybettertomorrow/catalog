import { useEffect, useMemo, useRef, useState } from "react";
import {
  approveCatalog,
  exportCatalogPdf,
  loadCatalog,
  loadVersions,
  previewCatalogPages,
  updateCatalog,
} from "./api/catalogApi";

const FIELD_ALIASES = {
  catalogId: ["catalog_id", "catalogId", "id"],
  versionId: ["version_id", "versionId", "version"],
  existingCatalog: [
    "existing_catalog",
    "existingCatalog",
    "source_catalog",
    "sourceCatalog",
    "original_catalog",
    "originalCatalog",
    "before",
    "catalog",
  ],
  updatedCatalog: [
    "updated_catalog",
    "updatedCatalog",
    "generated_catalog",
    "generatedCatalog",
    "after",
    "result",
  ],
  detectedChanges: [
    "detected_changes",
    "detectedChanges",
    "changes",
    "change_summary",
    "changeSummary",
    "summary",
  ],
  operations: ["operations", "operation_plan", "operationPlan"],
  plannedChanges: ["planned_changes", "plannedChanges"],
  aiMetadata: ["ai_metadata", "aiMetadata", "metadata"],
  layoutPreview: ["layout_preview", "layoutPreview"],
  versions: ["versions", "version_history", "versionHistory", "history"],
};

export default function App() {
  const [catalogId, setCatalogId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [existingCatalog, setExistingCatalog] = useState("");
  const [updatedCatalog, setUpdatedCatalog] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [prompt, setPrompt] = useState("");
  const [attachments, setAttachments] = useState([]);
  const [detectedChanges, setDetectedChanges] = useState([]);
  const [operations, setOperations] = useState([]);
  const [plannedChanges, setPlannedChanges] = useState([]);
  const [aiMetadata, setAiMetadata] = useState(null);
  const [layoutPreview, setLayoutPreview] = useState(null);
  const [versionHistory, setVersionHistory] = useState([]);
  const [previewMode, setPreviewMode] = useState("side");
  const [selectedVersionIndex, setSelectedVersionIndex] = useState("");
  const [status, setStatus] = useState("Ready");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [pdfExport, setPdfExport] = useState(null);
  const [pdfPreviews, setPdfPreviews] = useState({ before: null, after: null });
  const [pdfView, setPdfView] = useState({
    scrollLeftRatio: 0,
    scrollTopRatio: 0,
    zoom: 1,
  });

  const changeCount = Array.isArray(detectedChanges)
    ? detectedChanges.length
    : detectedChanges
      ? 1
      : 0;

  const selectedVersion = useMemo(() => {
    if (selectedVersionIndex === "") {
      return null;
    }
    return versionHistory[Number(selectedVersionIndex)] || null;
  }, [selectedVersionIndex, versionHistory]);

  useEffect(() => {
    return () => {
      if (pdfExport?.objectUrl) {
        URL.revokeObjectURL(pdfExport.objectUrl);
      }
    };
  }, [pdfExport]);

  useEffect(() => {
    const activeCatalogId = catalogId.trim();
    if (!activeCatalogId || (!existingCatalog.trim() && !updatedCatalog.trim())) {
      setPdfPreviews({ before: null, after: null });
      return;
    }

    let cancelled = false;
    async function loadPdfPreviews() {
      const [beforeResult, afterResult] = await Promise.allSettled([
        previewCatalogPages({
          catalogId: activeCatalogId,
          versionId,
          kind: "before",
        }),
        previewCatalogPages({
          catalogId: activeCatalogId,
          versionId,
          kind: "after",
        }),
      ]);

      if (cancelled) {
        return;
      }

      setPdfPreviews({
        before:
          beforeResult.status === "fulfilled" && Array.isArray(beforeResult.value.pages)
            ? beforeResult.value.pages
            : null,
        after:
          afterResult.status === "fulfilled" && Array.isArray(afterResult.value.pages)
            ? afterResult.value.pages
            : null,
      });
    }

    loadPdfPreviews();
    return () => {
      cancelled = true;
    };
  }, [catalogId, versionId, existingCatalog, updatedCatalog]);

  async function runAction(label, action) {
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(err.message || "Request failed.");
    } finally {
      setBusy("");
    }
  }

  function applyCatalogPayload(payload) {
    const data = unwrapPayload(payload);
    const nextCatalogId = firstValue(data, FIELD_ALIASES.catalogId);
    const nextVersionId = firstValue(data, FIELD_ALIASES.versionId);
    const nextExisting = firstValue(data, FIELD_ALIASES.existingCatalog);
    const nextUpdated = firstValue(data, FIELD_ALIASES.updatedCatalog);
    const nextChanges = firstValue(data, FIELD_ALIASES.detectedChanges);
    const nextOperations = firstValue(data, FIELD_ALIASES.operations);
    const nextPlannedChanges = firstValue(data, FIELD_ALIASES.plannedChanges);
    const nextAiMetadata = firstValue(data, FIELD_ALIASES.aiMetadata);
    const nextLayoutPreview = firstValue(data, FIELD_ALIASES.layoutPreview);
    const nextVersions = extractVersions(data);

    if (nextCatalogId) {
      setCatalogId(String(nextCatalogId));
    }
    if (nextVersionId) {
      setVersionId(String(nextVersionId));
    }
    if (nextExisting !== undefined) {
      setExistingCatalog(stringifyCatalog(nextExisting));
    }
    if (nextUpdated !== undefined) {
      setUpdatedCatalog(stringifyCatalog(nextUpdated));
    }
    if (nextChanges !== undefined) {
      setDetectedChanges(nextChanges);
    }
    if (nextOperations !== undefined) {
      setOperations(Array.isArray(nextOperations) ? nextOperations : [nextOperations]);
    }
    if (nextPlannedChanges !== undefined) {
      setPlannedChanges(
        Array.isArray(nextPlannedChanges) ? nextPlannedChanges : [nextPlannedChanges],
      );
    }
    if (nextAiMetadata !== undefined) {
      setAiMetadata(nextAiMetadata);
    }
    if (nextLayoutPreview !== undefined) {
      setLayoutPreview(nextLayoutPreview);
    }
    if (nextVersions.length) {
      setVersionHistory((current) => mergeVersions(current, nextVersions));
    }
  }

  function handleLoadCatalog() {
    if (!catalogId.trim()) {
      setError("Catalog ID is required.");
      return;
    }
    runAction("load", async () => {
      const payload = await loadCatalog(catalogId.trim());
      applyCatalogPayload(payload);
      setStatus("Catalog loaded.");
      await handleRefreshVersions(false);
    });
  }

  async function handleRefreshVersions(showError = true) {
    if (!catalogId.trim()) {
      if (showError) {
        setError("Catalog ID is required.");
      }
      return;
    }
    const payload = await loadVersions(catalogId.trim());
    const versions = extractVersions(payload);
    setVersionHistory(versions);
    setSelectedVersionIndex("");
    setStatus(`${versions.length} version(s) loaded.`);
  }

  function handleGenerate() {
    if (!prompt.trim()) {
      setError("Prompt is required.");
      return;
    }
    if (!catalogId.trim() && !existingCatalog.trim() && attachments.length === 0) {
      setError("Provide a catalog ID, existing source, or source attachment before generating.");
      return;
    }
    runAction("generate", async () => {
      const payload = await updateCatalog({
        catalogId: catalogId.trim(),
        existingCatalog,
        prompt,
        attachments,
      });
      applyCatalogPayload(payload);
      setStatus("Updated catalog generated.");
    });
  }

  function handleApprove() {
    if (!updatedCatalog.trim()) {
      setError("Updated catalog is required.");
      return;
    }
    runAction("approve", async () => {
      const payload = await approveCatalog({
        catalogId: catalogId.trim(),
        versionId,
        updatedCatalog,
      });
      applyCatalogPayload(payload);
      setStatus("Catalog approved.");
    });
  }

  function handleExportPdf() {
    if (!updatedCatalog.trim()) {
      setError("Updated catalog is required.");
      return;
    }
    runAction("export", async () => {
      const result = await exportCatalogPdf({
        catalogId: catalogId.trim(),
        versionId,
        updatedCatalog,
      });
      if (pdfExport?.objectUrl) {
        URL.revokeObjectURL(pdfExport.objectUrl);
      }
      if (result.blob) {
        setPdfExport({
          objectUrl: URL.createObjectURL(result.blob),
          fileName: result.fileName || pdfFileName(catalogId, versionId),
        });
      } else {
        setPdfExport({
          downloadUrl: result.downloadUrl,
          fileName: result.fileName || pdfFileName(catalogId, versionId),
        });
      }
      setStatus("PDF export ready.");
    });
  }

  async function handleSourceFile(event) {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    try {
      const text = await file.text();
      setSourceText(text);
      setExistingCatalog(text);
      setStatus("Existing catalog file loaded.");
    } catch {
      setError("Uploaded source file could not be read as text.");
    }
  }

  function handleUseVersion() {
    if (!selectedVersion) {
      return;
    }
    applyCatalogPayload(selectedVersion);
    setStatus("Selected version loaded into preview.");
  }

  return (
    <main className="app-shell">
      <header className="hero">
        <div>
          <p className="eyebrow">AI Catalog Workflow</p>
          <h1>AI Catalog Editor</h1>
        </div>
        <div className="hero-badges">
          <span>{catalogId || "No catalog selected"}</span>
          <span>{versionHistory.length} versions</span>
          <span>{changeCount} changes</span>
          <span>{status}</span>
        </div>
      </header>

      <section className="toolbar">
        <label>
          <span>Catalog ID</span>
          <input
            value={catalogId}
            onChange={(event) => setCatalogId(event.target.value)}
            placeholder="Enter catalog ID"
          />
        </label>
        <button type="button" onClick={handleLoadCatalog} disabled={busy === "load"}>
          Load Catalog
        </button>
        <button
          type="button"
          onClick={() => runAction("versions", () => handleRefreshVersions(true))}
          disabled={busy === "versions"}
        >
          Refresh Versions
        </button>
      </section>

      {(error || status) && (
        <section className="message-row">
          {error && <div className="message error">{error}</div>}
          {!error && status && <div className="message">{status}</div>}
        </section>
      )}

      <section className="workspace">
        <section className="panel preview-panel">
          <div className="panel-title">
            <div>
              <p className="eyebrow">Left Panel</p>
              <h2>Catalog Preview</h2>
            </div>
            <div className="segmented">
              <button
                type="button"
                className={previewMode === "side" ? "active" : ""}
                onClick={() => setPreviewMode("side")}
              >
                Side by Side
              </button>
              <button
                type="button"
                className={previewMode === "before" ? "active" : ""}
                onClick={() => setPreviewMode("before")}
              >
                Before
              </button>
              <button
                type="button"
                className={previewMode === "after" ? "active" : ""}
                onClick={() => setPreviewMode("after")}
              >
                After
              </button>
            </div>
          </div>

          <PdfPreviewControls view={pdfView} onViewChange={setPdfView} />

          <div className={`preview-grid mode-${previewMode}`}>
            {(previewMode === "side" || previewMode === "before") && (
              <PreviewBox
                title="Existing Catalog Preview"
                pages={pdfPreviews.before}
                view={pdfView}
                onViewChange={setPdfView}
              />
            )}
            {(previewMode === "side" || previewMode === "after") && (
              <PreviewBox
                title="Updated Catalog Preview"
                pages={pdfPreviews.after}
                view={pdfView}
                onViewChange={setPdfView}
              />
            )}
          </div>

          <div className="source-box">
            <h3>Catalog Source</h3>
            <textarea
              value={sourceText}
              onChange={(event) => setSourceText(event.target.value)}
              placeholder="Paste existing catalog text here"
            />
            <div className="inline-actions">
              <button
                type="button"
                onClick={() => {
                  setExistingCatalog(sourceText);
                  setStatus("Existing catalog source updated.");
                }}
              >
                Use Source Text
              </button>
              <label className="file-button">
                Upload Source
                <input type="file" accept=".txt,.md,.json,.csv" onChange={handleSourceFile} />
              </label>
            </div>
          </div>

          <div className="version-box">
            <h3>Version History</h3>
            <div className="version-actions">
              <select
                value={selectedVersionIndex}
                onChange={(event) => setSelectedVersionIndex(event.target.value)}
              >
                <option value="">Select version</option>
                {versionHistory.map((version, index) => (
                  <option key={versionKey(version, index)} value={index}>
                    {versionLabel(version)}
                  </option>
                ))}
              </select>
              <button type="button" onClick={handleUseVersion} disabled={!selectedVersion}>
                Use Selected
              </button>
            </div>
          </div>

          <div className="footer-actions">
            <button
              type="button"
              className="primary"
              onClick={handleApprove}
              disabled={!updatedCatalog || busy === "approve"}
            >
              Approve
            </button>
            <button
              type="button"
              onClick={handleExportPdf}
              disabled={!updatedCatalog || busy === "export"}
            >
              Export PDF
            </button>
            {pdfExport && (
              <a
                className="download-link"
                href={pdfExport.objectUrl || pdfExport.downloadUrl}
                download={pdfExport.objectUrl ? pdfExport.fileName : undefined}
                target={pdfExport.downloadUrl ? "_blank" : undefined}
                rel={pdfExport.downloadUrl ? "noreferrer" : undefined}
              >
                Download PDF
              </a>
            )}
          </div>
        </section>

        <aside className="panel command-panel">
          <div className="panel-title">
            <div>
              <p className="eyebrow">Right Panel</p>
              <h2>AI Edit Request</h2>
            </div>
          </div>

          <label>
            <span>Prompt Input Box</span>
            <textarea
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              placeholder="Describe what should change in the catalog"
            />
          </label>

          <label className="upload-card">
            <span>Attachment Upload</span>
            <input
              type="file"
              multiple
              onChange={(event) => setAttachments(Array.from(event.target.files || []))}
            />
            <small>
              {attachments.length
                ? `${attachments.length} attachment(s) selected`
                : "Attach supporting files for the backend to process."}
            </small>
          </label>

          <button
            type="button"
            className="primary wide"
            onClick={handleGenerate}
            disabled={!prompt.trim() || busy === "generate"}
          >
            Generate Updated Catalog
          </button>

          <section className="changes-box">
            <h3>Detected Changes Summary</h3>
            <ChangesList changes={detectedChanges} />
          </section>

          <section className="changes-box">
            <h3>AI Operation Plan</h3>
            <OperationPlan
              operations={operations}
              plannedChanges={plannedChanges}
              metadata={aiMetadata}
            />
          </section>

          <section className="changes-box">
            <h3>Layout Preview</h3>
            <LayoutPreview preview={layoutPreview} />
          </section>
        </aside>
      </section>
    </main>
  );
}

function PdfPreviewControls({ view, onViewChange }) {
  const zoomPercent = Math.round(view.zoom * 100);
  return (
    <div className="pdf-preview-controls">
      <span>Synced PDF View</span>
      <div className="pdf-preview-actions">
        <button
          type="button"
          aria-label="Zoom out"
          onClick={() => onViewChange((current) => nextZoomView(current, -0.1))}
        >
          -
        </button>
        <strong>{zoomPercent}%</strong>
        <button
          type="button"
          aria-label="Zoom in"
          onClick={() => onViewChange((current) => nextZoomView(current, 0.1))}
        >
          +
        </button>
        <button
          type="button"
          onClick={() =>
            onViewChange({
              scrollLeftRatio: 0,
              scrollTopRatio: 0,
              zoom: 1,
            })
          }
        >
          Reset
        </button>
      </div>
    </div>
  );
}

function PreviewBox({ title, pages, view, onViewChange }) {
  const viewportRef = useRef(null);
  const applyingScrollRef = useRef(false);
  const hasPages = Array.isArray(pages) && pages.length > 0;

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport || !hasPages) {
      return;
    }

    applyingScrollRef.current = true;
    const maxLeft = Math.max(viewport.scrollWidth - viewport.clientWidth, 0);
    const maxTop = Math.max(viewport.scrollHeight - viewport.clientHeight, 0);
    viewport.scrollLeft = maxLeft * view.scrollLeftRatio;
    viewport.scrollTop = maxTop * view.scrollTopRatio;
    requestAnimationFrame(() => {
      applyingScrollRef.current = false;
    });
  }, [hasPages, pages, view.scrollLeftRatio, view.scrollTopRatio, view.zoom]);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport || !hasPages) {
      return undefined;
    }

    function handlePreviewWheel(event) {
      if (!event.ctrlKey && !event.metaKey) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      onViewChange((current) => nextZoomView(current, event.deltaY > 0 ? -0.08 : 0.08));
    }

    viewport.addEventListener("wheel", handlePreviewWheel, { passive: false });
    return () => viewport.removeEventListener("wheel", handlePreviewWheel);
  }, [hasPages, onViewChange]);

  function handleScroll(event) {
    if (applyingScrollRef.current) {
      return;
    }
    const viewport = event.currentTarget;
    const maxLeft = Math.max(viewport.scrollWidth - viewport.clientWidth, 0);
    const maxTop = Math.max(viewport.scrollHeight - viewport.clientHeight, 0);
    onViewChange((current) => ({
      ...current,
      scrollLeftRatio: maxLeft ? viewport.scrollLeft / maxLeft : 0,
      scrollTopRatio: maxTop ? viewport.scrollTop / maxTop : 0,
    }));
  }

  return (
    <article className="preview-box">
      <h3>{title}</h3>
      {hasPages ? (
        <div
          className="pdf-preview-viewport"
          onScroll={handleScroll}
          ref={viewportRef}
        >
          <div className="pdf-page-stack">
            {pages.map((page) => (
              <img
                alt={`${title} page ${page.page_number}`}
                className="pdf-page-image"
                height={page.height}
                key={page.page_number}
                src={page.image}
                style={{ width: page.width * view.zoom }}
                width={page.width}
              />
            ))}
          </div>
        </div>
      ) : (
        <div className="pdf-preview-empty">PDF preview unavailable.</div>
      )}
    </article>
  );
}

function nextZoomView(current, delta) {
  return {
    ...current,
    zoom: clamp(current.zoom + delta, 0.5, 2.5),
  };
}

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

function LayoutPreview({ preview }) {
  if (!preview || typeof preview !== "object") {
    return <p className="empty">No layout preview generated yet.</p>;
  }

  const pages = Array.isArray(preview.pages) ? preview.pages : [];
  const warnings = Array.isArray(preview.warnings) ? preview.warnings : [];
  const imageRange = preview.rules?.image_height_range;

  return (
    <div className="operation-plan">
      <div className="metadata-strip">
        <span>{preview.template || "template"}</span>
        <span>{pages.length || 0} page(s)</span>
        <span>{preview.rules?.page_breaks || "page breaks"}</span>
        {imageRange && (
          <span>
            image {imageRange.min}-{imageRange.max}
          </span>
        )}
      </div>
      {warnings.length > 0 ? (
        <div className="changes-list">
          {warnings.map((warning, index) => (
            <article key={index} className="change-card">
              <strong>Layout Warning</strong>
              <span>{warning}</span>
            </article>
          ))}
        </div>
      ) : (
        <p className="empty">Layout rules passed without warnings.</p>
      )}
    </div>
  );
}

function OperationPlan({ operations, plannedChanges, metadata }) {
  const normalizedOperations = Array.isArray(operations) ? operations : [];
  const normalizedPlannedChanges = Array.isArray(plannedChanges) ? plannedChanges : [];
  const hasPlan = normalizedOperations.length || normalizedPlannedChanges.length;

  if (!hasPlan) {
    return <p className="empty">No operation plan generated yet.</p>;
  }

  return (
    <div className="operation-plan">
      {metadata && (
        <div className="metadata-strip">
          <span>{metadata.planner || "planner"}</span>
          {metadata.model && <span>{metadata.model}</span>}
          <span>{metadata.attachment_count || 0} attachments</span>
        </div>
      )}
      <div className="changes-list">
        {normalizedOperations.map((operation, index) => (
          <article key={index} className="change-card operation-card">
            <strong>{operationLabel(operation, index)}</strong>
            <span>{operationDetail(operation)}</span>
          </article>
        ))}
      </div>
      {normalizedPlannedChanges.length > 0 && (
        <details className="planned-details">
          <summary>Planner summary</summary>
          <ChangesList changes={normalizedPlannedChanges} />
        </details>
      )}
    </div>
  );
}

function ChangesList({ changes }) {
  if (!changes || (Array.isArray(changes) && !changes.length)) {
    return <p className="empty">No detected changes yet.</p>;
  }

  const normalized = Array.isArray(changes) ? changes : [changes];
  return (
    <div className="changes-list">
      {normalized.map((change, index) => {
        if (typeof change !== "object" || change === null) {
          return <p key={index}>{String(change)}</p>;
        }
        const title = [change.type || change.action || `Change ${index + 1}`, change.section]
          .filter(Boolean)
          .join(": ");
        return (
          <article key={index} className="change-card">
            <strong>{title}</strong>
            <span>{change.detail || change.description || change.summary || ""}</span>
          </article>
        );
      })}
    </div>
  );
}

function operationLabel(operation, index) {
  if (!operation || typeof operation !== "object") {
    return `Operation ${index + 1}`;
  }
  return String(operation.type || `Operation ${index + 1}`).replace(/_/g, " ");
}

function operationDetail(operation) {
  if (!operation || typeof operation !== "object") {
    return "";
  }
  if (operation.type === "update_spec") {
    return `${operation.field || "Specification"} -> ${operation.value || ""}`;
  }
  if (operation.type === "add_list_item" || operation.type === "remove_list_item") {
    return `${operation.section || "section"}: ${operation.item || operation.value || ""}`;
  }
  if (operation.type === "replace_text") {
    if (operation.target === "title") {
      return `Title -> ${operation.value || ""}`;
    }
    return `${operation.find || "text"} -> ${operation.replace || operation.value || ""}`;
  }
  if (operation.type === "replace_image") {
    return operation.asset?.name || "Image attachment selected.";
  }
  if (operation.type === "translate_catalog") {
    return `Language -> ${operation.language || ""}`;
  }
  return operation.note || operation.value || operation.confidence || "";
}

function unwrapPayload(payload) {
  return payload?.data && typeof payload.data === "object" ? payload.data : payload;
}

function firstValue(payload, keys) {
  if (!payload || typeof payload !== "object") {
    return undefined;
  }
  for (const key of keys) {
    if (payload[key] !== undefined && payload[key] !== null) {
      return payload[key];
    }
  }
  return undefined;
}

function extractVersions(payload) {
  const data = unwrapPayload(payload);
  const versions = firstValue(data, FIELD_ALIASES.versions);
  if (Array.isArray(versions)) {
    return versions;
  }
  if (versions && typeof versions === "object") {
    return [versions];
  }
  const versionId = firstValue(data, FIELD_ALIASES.versionId);
  return versionId ? [data] : [];
}

function mergeVersions(current, incoming) {
  const seen = new Set(current.map((item, index) => versionKey(item, index)));
  const merged = [...current];
  incoming.forEach((version, index) => {
    const key = versionKey(version, index);
    if (!seen.has(key)) {
      merged.unshift(version);
      seen.add(key);
    }
  });
  return merged;
}

function versionKey(version, fallback) {
  return String(
    version?.version_id ||
      version?.versionId ||
      version?.id ||
      version?.version ||
      fallback,
  );
}

function versionLabel(version) {
  if (!version || typeof version !== "object") {
    return String(version);
  }
  return [
    version.version_id || version.versionId || version.id || version.version || "Version",
    version.status,
    version.created_at || version.createdAt,
  ]
    .filter(Boolean)
    .join(" | ");
}

function stringifyCatalog(value) {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function pdfFileName(catalogId, versionId) {
  const identifier = versionId || catalogId || "catalog";
  return `${String(identifier).replace(/[^A-Za-z0-9_.-]+/g, "-")}.pdf`;
}

const API_BASE_URL = normalizeBaseUrl(
  import.meta.env.VITE_CATALOG_API_BASE_URL || "/api",
);
const API_TOKEN = import.meta.env.VITE_CATALOG_API_TOKEN || "";

export async function loadCatalog(catalogId) {
  return request(`/catalog/${encodeURIComponent(catalogId)}`);
}

export async function loadVersions(catalogId) {
  return request(`/catalog/${encodeURIComponent(catalogId)}/versions`);
}

export async function updateCatalog({
  catalogId,
  existingCatalog,
  prompt,
  attachments,
}) {
  const formData = new FormData();
  formData.append("prompt", prompt);
  if (catalogId) {
    formData.append("catalog_id", catalogId);
  }
  if (existingCatalog) {
    formData.append("existing_catalog", existingCatalog);
  }
  attachments.forEach((file) => formData.append("attachments", file));

  return request("/catalog/update", {
    method: "POST",
    body: formData,
  });
}

export async function approveCatalog({ catalogId, versionId, updatedCatalog }) {
  return request("/catalog/approve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      catalog_id: catalogId || undefined,
      version_id: versionId || undefined,
      updated_catalog: updatedCatalog,
    }),
  });
}

export async function exportCatalogPdf({ catalogId, versionId, updatedCatalog }) {
  const response = await fetch(apiUrl("/catalog/export-pdf"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({
      catalog_id: catalogId || undefined,
      version_id: versionId || undefined,
      updated_catalog: updatedCatalog,
    }),
  });

  if (!response.ok) {
    throw new Error(await errorMessage(response));
  }

  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/pdf")) {
    return {
      blob: await response.blob(),
      fileName: fileNameFromDisposition(response.headers.get("content-disposition")),
    };
  }

  const payload = await response.json();
  return {
    downloadUrl: payload.download_url || payload.downloadUrl || payload.url,
    fileName: payload.file_name || payload.fileName,
  };
}

export async function previewCatalogPdf({ catalogId, versionId, kind }) {
  const response = await fetch(apiUrl("/catalog/preview-pdf"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({
      catalog_id: catalogId || undefined,
      version_id: versionId || undefined,
      kind,
    }),
  });

  if (!response.ok) {
    throw new Error(await errorMessage(response));
  }

  return response.blob();
}

export async function previewCatalogPages({ catalogId, versionId, kind }) {
  return request("/catalog/preview-pages", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      catalog_id: catalogId || undefined,
      version_id: versionId || undefined,
      kind,
    }),
  });
}

async function request(path, options = {}) {
  const response = await fetch(apiUrl(path), {
    ...options,
    headers: authHeaders(options.headers),
  });

  if (!response.ok) {
    throw new Error(await errorMessage(response));
  }

  return response.json();
}

function apiUrl(path) {
  return `${API_BASE_URL}${path}`;
}

function normalizeBaseUrl(value) {
  return value.replace(/\/+$/, "");
}

function authHeaders(headers = {}) {
  if (!API_TOKEN) {
    return headers;
  }
  return {
    ...headers,
    Authorization: `Bearer ${API_TOKEN}`,
  };
}

async function errorMessage(response) {
  try {
    const payload = await response.json();
    return payload.error || payload.message || payload.detail || response.statusText;
  } catch {
    return response.statusText;
  }
}

function fileNameFromDisposition(value) {
  if (!value) {
    return null;
  }
  const match = value.match(/filename="?([^";]+)"?/);
  return match ? match[1] : null;
}

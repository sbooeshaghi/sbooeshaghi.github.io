(() => {
  const root = document.querySelector("[data-work-relations]");
  const dataElement = document.getElementById("workRelationData");
  if (!root || !dataElement) return;

  const data = JSON.parse(dataElement.textContent);
  const relationTypes = [...(data.relationTypes || [])];
  const versionTab = relationTypes.findIndex((type) => type.id === "versions");
  relationTypes.splice(versionTab === -1 ? relationTypes.length : versionTab + 1, 0, {
    id: "figures",
    label: "Figures",
  });
  const connections = data.connections || [];
  const loaded = new Set();
  const pending = new Map();
  let wantedObject = "";
  const sourceConnections = new Map(
    connections
      .filter((connection) => connection.type === "sources" && connection.objectId)
      .map((connection) => [connection.objectId, connection])
  );
  let selectedType = window.location.hash === "#figures" ? "figures" : (
    relationTypes.find((type) => data.counts?.[type.id] || connections.some((connection) => connection.type === type.id))
      ?.id || relationTypes[0]?.id || ""
  );
  let selectedId = defaultSelection();
  let figures;
  let figureRequest;
  let figureLoadFailed = false;

  const relationTabs = root.querySelector("[data-relation-tabs]");
  const relationList = root.querySelector("[data-relation-list]");
  const relationDetail = root.querySelector(".relationship-detail");
  const detailLabel = root.querySelector("[data-relation-label]");
  const detailTitle = root.querySelector("[data-relation-title]");
  const detailIdentifiers = root.querySelector("[data-relation-identifiers]");
  const detailStatement = root.querySelector("[data-relation-statement]");
  const supportingClaims = root.querySelector("[data-supporting-claims]");
  const supportingClaimList = root.querySelector("[data-supporting-claim-list]");
  const evidenceDetails = root.querySelector("[data-relation-evidence]");
  const evidenceSummary = root.querySelector("[data-evidence-summary]");
  const evidenceRows = root.querySelector("[data-evidence-rows]");
  const versionCitation = root.querySelector("[data-version-citation]");
  const bibtexCode = root.querySelector("[data-bibtex-code]");
  const copyBibTeX = root.querySelector("[data-copy-bibtex]");

  function escapeHTML(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/\"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function truncateText(value, maxLength = 96) {
    const text = String(value || "").trim();
    if (text.length <= maxLength) return text;
    return `${text.slice(0, maxLength - 3).trimEnd()}...`;
  }

  function identifierHref(identifier) {
    if (identifier.namespace === "doi") return `https://doi.org/${identifier.value}`;
    if (["orcid", "url"].includes(identifier.namespace)) return identifier.value;
    return "";
  }

  function identifierLabel(identifier) {
    const value = identifier.namespace === "orcid"
      ? identifier.value.replace(/^https:\/\/orcid\.org\//, "")
      : identifier.value;
    return `${identifier.namespace.toUpperCase()}: ${value}`;
  }

  function objectHref(connection) {
    return connection.objectId
      ? `/object.html?id=${encodeURIComponent(connection.objectId)}`
      : "";
  }

  function visibleConnections() {
    return connections.filter((connection) => connection.type === selectedType);
  }

  function defaultSelection(target = "") {
    const rows = visibleConnections();
    if (target) return rows.find(c => c.objectId === target || c.id === target)?.id || "";
    return selectedType === "authors" ? "" : rows[0]?.id || "";
  }

  function selectedConnection() {
    return visibleConnections().find((connection) => connection.id === selectedId) || null;
  }

  function selectedRelationType() {
    return relationTypes.find((type) => type.id === selectedType);
  }

  function sourceLabel(evidence) {
    const page = Number.isInteger(evidence.page) ? `p. ${evidence.page}` : "";
    const source = String(evidence.source || "")
      .replace(/^source:(?:pdf|text):/, "")
      .replace(/^document:/, "")
      .replaceAll("-", " ");
    return [page, source].filter(Boolean).join(" · ") || "Source text";
  }

  function sourceConnection(evidence) {
    const sourceId = String(evidence.source || "");
    const documentId =
      evidence.properties?.document_id || sourceId.replace(/^source:(?:pdf|text):/, "");
    return sourceConnections.get(documentId) || null;
  }

  function sourceCell(evidence) {
    const connection = sourceConnection(evidence);
    const label = escapeHTML(
      connection ? connection.title : sourceLabel({ ...evidence, page: null })
    );
    if (!connection) return label;
    const cardId = `relation-card-${connection.id}`;
    return `<a class="evidence-source-link" href="#${escapeHTML(cardId)}" data-source-relation-id="${escapeHTML(connection.id)}">${label}</a>`;
  }

  function renderTabs() {
    relationTabs.innerHTML = relationTypes
      .map((type) => {
        const count = data.counts?.[type.id] ?? (type.id === "figures"
          ? figures?.length
          : connections.filter((connection) => connection.type === type.id).length);
        const selected = type.id === selectedType;
        return `
          <button
            class="relation-tab${selected ? " is-selected" : ""}"
            type="button"
            role="tab"
            aria-selected="${selected}"
            data-relation-type="${escapeHTML(type.id)}"
          >
            <span>${escapeHTML(type.label)}</span>
            ${count === undefined ? "" : `<span class="relation-tab-count">${count}</span>`}
          </button>`;
      })
      .join("");

    relationTabs.querySelectorAll("[data-relation-type]").forEach((button) => {
      button.addEventListener("click", () => {
        selectTab(button.dataset.relationType, true);
      });
    });
  }

  function selectTab(type, focus = false, target = "") {
    selectedType = type;
    wantedObject = target;
    selectedId = defaultSelection(target);
    if (type === "figures" && window.location.hash !== "#figures") {
      window.history.replaceState(null, "", "#figures");
    } else if (type !== "figures" && window.location.hash === "#figures") {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    render();
    if (focus) relationTabs.querySelector('[aria-selected="true"]')?.focus({ preventScroll: true });
  }

  function renderFigures() {
    if (figures === undefined) {
      relationList.innerHTML = figureLoadFailed
        ? '<p class="relation-empty" role="status">The figure gallery could not be loaded. <button type="button" data-retry-figures>Try again</button></p>'
        : '<p class="relation-empty" role="status">Loading figures…</p>';
      relationList.querySelector("[data-retry-figures]")?.addEventListener("click", () => {
        figureLoadFailed = false;
        selectTab("figures", true);
      });
      if (!figureRequest && !figureLoadFailed) {
        figureRequest = fetch(data.base ? data.base + "figures.json" : "../db/work-figures.json")
          .then((response) => {
            if (!response.ok) throw new Error("Figure manifest unavailable");
            return response.json();
          })
          .then((manifest) => {
            if (!data.base && manifest.schema_version !== "work-figures-v1") throw new Error("Unknown figure manifest");
            figures = data.base ? manifest : manifest.works[data.work.id] || [];
            renderTabs();
          })
          .catch(() => { figureLoadFailed = true; })
          .finally(() => {
            figureRequest = null;
            if (selectedType === "figures") renderFigures();
          });
      }
      return;
    }

    relationList.innerHTML = figures.length
      ? figures.map((figure) => {
          const imageUrl = escapeHTML(`..${figure.url}`);
          const label = escapeHTML(figure.label);
          return `
            <figure class="work-figure">
              <a class="work-figure-image" href="${imageUrl}" aria-label="Open ${label} at full size">
                <img src="${imageUrl}" alt="${label}" width="${escapeHTML(figure.width)}" height="${escapeHTML(figure.height)}" loading="lazy" decoding="async">
              </a>
              <figcaption>
                <p class="work-figure-caption"><strong>${label}</strong> ${escapeHTML(figure.caption)}</p>
                <p class="work-figure-credit">
                  ${escapeHTML(figure.credit)} ·
                  <a href="${escapeHTML(figure.source_url)}">Source</a> ·
                  <a href="${escapeHTML(figure.license_url)}">License</a>
                </p>
              </figcaption>
            </figure>`;
        }).join("")
      : '<p class="relation-empty">No figures are hosted here yet. See <button type="button" data-figure-versions>Versions</button> for the original publication.</p>';
    relationList.querySelector("[data-figure-versions]")?.addEventListener("click", () => {
      selectTab("versions", true);
    });
  }

  function renderList() {
    const visible = visibleConnections();
    relationList.classList.toggle("author-options", selectedType === "authors");
    relationList.innerHTML = visible.length
      ? visible
          .map((connection) => {
            const content = connection.type === "authors" ? escapeHTML(connection.title)
              : ["claims", "results"].includes(connection.type)
                ? `<span class="reason-card-reason">${escapeHTML(connection.description)}</span>`
                : `
                  <span class="reason-card-title">${escapeHTML(connection.title)}</span>
                  <span class="reason-card-reason">${escapeHTML(connection.description)}</span>`;
            return `
              <button
                id="relation-card-${escapeHTML(connection.id)}"
                class="reason-card${connection.id === selectedId ? " is-selected" : ""}"
                type="button"
                aria-pressed="${connection.id === selectedId}"
                data-relation-id="${escapeHTML(connection.id)}"
              >
                ${content}
              </button>`;
          })
          .join("")
      : '<p class="relation-empty">No indexed relations of this kind yet.</p>';

    relationList.querySelectorAll("[data-relation-id]").forEach((button) => {
      button.addEventListener("click", () => {
        selectedId = button.dataset.relationId;
        const prior = relationList.querySelector(".is-selected");
        if (prior) {
          prior.classList.remove("is-selected");
          prior.setAttribute("aria-pressed", "false");
        }
        button.classList.add("is-selected");
        button.setAttribute("aria-pressed", "true");
        renderDetail();
      });
    });
  }

  function renderDetail() {
    const connection = selectedConnection();
    const type = selectedRelationType();
    detailLabel.textContent = type?.label || "Relation";

    relationDetail.hidden = !connection;
    if (!connection) return;

    const evidence = connection.evidence || [];
    const isClaim = connection.type === "claims";
    const isResult = connection.type === "results";
    const title = isClaim || isResult
      ? truncateText(connection.description)
      : connection.title;
    const identifiers = connection.identifiers || [];
    const href = objectHref(connection);
    detailTitle.innerHTML = href
      ? `<a href="${escapeHTML(href)}">${escapeHTML(title)}</a>`
      : escapeHTML(title);
    detailIdentifiers.hidden = !identifiers.length;
    detailIdentifiers.innerHTML = identifiers
      .map((identifier) => {
        const label = escapeHTML(identifierLabel(identifier));
        const href = identifierHref(identifier);
        return href
          ? `<a href="${escapeHTML(href)}" target="_blank" rel="noopener noreferrer">${label}</a>`
          : `<span>${label}</span>`;
      })
      .join("");
    detailStatement.hidden = isClaim;
    detailStatement.textContent = isClaim
      ? ""
      : isResult
        ? connection.description
        : connection.statement || connection.description;
    const claims = connection.supportingClaims || [];
    supportingClaims.hidden = !(isResult && claims.length);
    supportingClaimList.innerHTML = claims
      .map(
        (claim) => `
          <li>
            <button type="button" data-supporting-claim-id="${escapeHTML(claim.objectId)}">
              ${escapeHTML(claim.statement)}
            </button>
          </li>`
      )
      .join("");
    supportingClaimList.querySelectorAll("[data-supporting-claim-id]").forEach((button) => {
      button.addEventListener("click", () => {
        selectTab("claims", true, button.dataset.supportingClaimId);
      });
    });
    versionCitation.hidden = !(connection.type === "versions" && connection.bibtex);
    bibtexCode.textContent = connection.bibtex || "";
    evidenceSummary.textContent = evidence.length === 1 ? "1 span" : `${evidence.length} spans`;
    evidenceRows.innerHTML = evidence.length
      ? evidence
          .map(
            (item) => `
              <tr>
                <td>${escapeHTML(item.span)}</td>
                <td>${sourceCell(item)}</td>
              </tr>`
          )
          .join("")
      : '<tr class="relationship-evidence-empty"><td colspan="2">This connection is grounded in accepted metadata.</td></tr>';
    evidenceRows.querySelectorAll("[data-source-relation-id]").forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        selectTab("sources", true, link.dataset.sourceRelationId);
      });
    });
    evidenceDetails.hidden = isResult;
  }

  function render() {
    const showingFigures = selectedType === "figures";
    root.classList.toggle("showing-work-figures", showingFigures);
    relationDetail.hidden = showingFigures;
    renderTabs();
    if (showingFigures) {
      renderFigures();
    } else if (data.base && !loaded.has(selectedType)) {
      const type = selectedType;
      relationDetail.hidden = true;
      relationList.innerHTML = '<p role="status">Loading records…</p>';
      if (!pending.has(type)) {
        pending.set(type, fetch(data.base + type + ".json").then(r => {
          if (!r.ok) throw new Error("Missing relation records");
          return r.json();
        }).then(payload => {
          connections.push(...payload.connections);
          for (const c of payload.sources) sourceConnections.set(c.objectId, c);
          loaded.add(type);
          if (type === selectedType) {
            selectedId = defaultSelection(wantedObject);
            render();
          }
        }).catch(() => {
          if (type !== selectedType) return;
          relationList.innerHTML = '<p role="status">Records could not be loaded. <button type="button">Try again</button></p>';
          relationList.querySelector("button").addEventListener("click", render);
        }).finally(() => pending.delete(type)));
      }
    } else {
      renderList();
      renderDetail();
    }
  }

  copyBibTeX.addEventListener("click", async () => {
    const value = bibtexCode.textContent;
    const original = copyBibTeX.textContent;
    try {
      await navigator.clipboard.writeText(value);
      copyBibTeX.textContent = "Copied";
    } catch {
      const textarea = document.createElement("textarea");
      textarea.value = value;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      copyBibTeX.textContent = document.execCommand("copy") ? "Copied" : "Copy failed";
      textarea.remove();
    }
    window.setTimeout(() => {
      copyBibTeX.textContent = original;
    }, 1200);
  });

  render();
  root.classList.add("is-ready");
})();

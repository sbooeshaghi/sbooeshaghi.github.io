(() => {
  const KIND_DETAILS = {
    work: { singular: "Work", plural: "Works", breadcrumb: "Work", order: 0 },
    publication: { singular: "Publication", plural: "Publications", breadcrumb: "Publication", order: 1 },
    person: { singular: "Person", plural: "Authors", breadcrumb: "Author", order: 2 },
    result: { singular: "Result", plural: "Results", breadcrumb: "Result", order: 3 },
    claim: { singular: "Claim", plural: "Claims", breadcrumb: "Claim", order: 4 },
    software: { singular: "Software", plural: "Software", breadcrumb: "Software", order: 5 },
    source_document: { singular: "Source", plural: "Sources", breadcrumb: "Source", order: 6 },
  };

  const status = document.querySelector("[data-object-status]");
  const content = document.querySelector("[data-object-content]");
  const breadcrumb = document.querySelector("[data-object-breadcrumb]");
  const kindBreadcrumb = document.querySelector("[data-object-kind-breadcrumb]");
  const objectKind = document.querySelector("[data-object-kind]");
  const objectTitle = document.querySelector("[data-object-title]");
  const objectDescription = document.querySelector("[data-object-description]");
  const objectIdentifiers = document.querySelector("[data-object-identifiers]");
  const relationCount = document.querySelector("[data-object-relation-count]");
  const kindCount = document.querySelector("[data-object-kind-count]");
  const tabs = document.querySelector("[data-object-tabs]");
  const relationList = document.querySelector("[data-object-relations]");
  const detailKind = document.querySelector("[data-relation-kind]");
  const detailTitle = document.querySelector("[data-relation-title]");
  const detailIdentifiers = document.querySelector("[data-relation-identifiers]");
  const detailStatement = document.querySelector("[data-relation-statement]");
  const evidenceDetails = document.querySelector("[data-relation-evidence]");
  const evidenceSummary = document.querySelector("[data-evidence-summary]");
  const evidenceRows = document.querySelector("[data-evidence-rows]");

  let view;
  let relationCounts = {};
  let selectedKind = "";
  let selectedRelationId = "";
  let relationRequest = 0;

  function kindDetails(kind) {
    return KIND_DETAILS[kind] || {
      singular: kind.replaceAll("_", " "),
      plural: kind.replaceAll("_", " "),
      breadcrumb: kind.replaceAll("_", " "),
      order: Number.MAX_SAFE_INTEGER,
    };
  }

  function objectHref(object) {
    return object.path || "";
  }

  function identifierHref(identifier) {
    if (identifier.namespace === "doi" && /^10\.\d{4,9}\/[^\s\\]+$/i.test(identifier.value)) {
      return `https://doi.org/${identifier.value}`;
    }
    if (identifier.namespace === "orcid") {
      const match = /^(?:https?:\/\/orcid\.org\/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])$/i.exec(identifier.value);
      return match ? `https://orcid.org/${match[1]}` : "";
    }
    if (["url", "repository", "package_registry"].includes(identifier.namespace)) {
      if (!/^https?:\/\//i.test(identifier.value) || /[\s\\]/.test(identifier.value)) return "";
      try {
        const url = new URL(identifier.value);
        return url.hostname && !url.username && !url.password ? identifier.value : "";
      } catch {
        return "";
      }
    }
    if (identifier.namespace === "pmid" && /^\d+$/.test(identifier.value)) {
      return `https://pubmed.ncbi.nlm.nih.gov/${identifier.value}/`;
    }
    if (identifier.namespace === "arxiv" && /^(?:arXiv:)?[\w./-]+$/i.test(identifier.value)) {
      return `https://arxiv.org/abs/${identifier.value.replace(/^arXiv:/i, "")}`;
    }
    return "";
  }

  function identifierLabel(identifier) {
    const value = identifier.namespace === "orcid"
      ? identifier.value.replace(/^https:\/\/orcid\.org\//, "")
      : identifier.value;
    return `${identifier.namespace.toUpperCase()}: ${value}`;
  }

  function renderIdentifiers(container, identifiers) {
    container.replaceChildren();
    const shown = new Set();
    for (const identifier of identifiers) {
      const href = identifierHref(identifier);
      if (!href || shown.has(href)) continue;
      shown.add(href);
      const element = document.createElement("a");
      element.textContent = identifierLabel(identifier);
      element.href = href;
      element.target = "_blank";
      element.rel = "noopener noreferrer";
      container.append(element);
    }
    container.hidden = !shown.size;
  }

  function visibleRelations() {
    return view.relations.filter((relation) => relation.object.kind === selectedKind);
  }

  function selectedRelation() {
    return visibleRelations().find((relation) => relation.id === selectedRelationId) || null;
  }

  function renderTabs() {
    const kinds = Object.keys(relationCounts).sort(
      (left, right) => kindDetails(left).order - kindDetails(right).order
    );
    tabs.replaceChildren();

    for (const kind of kinds) {
      const button = document.createElement("button");
      const selected = kind === selectedKind;
      button.className = `relation-tab${selected ? " is-selected" : ""}`;
      button.type = "button";
      button.role = "tab";
      button.ariaSelected = String(selected);
      button.dataset.objectKind = kind;

      const label = document.createElement("span");
      label.textContent = kindDetails(kind).plural;
      const count = document.createElement("span");
      count.className = "relation-tab-count";
      count.textContent = String(relationCounts[kind]);
      button.append(label, count);
      button.addEventListener("click", async () => {
        if (kind === selectedKind) return;
        selectedKind = kind;
        selectedRelationId = "";
        view.relations = [];
        renderTabs();
        relationList.textContent = "Loading relations...";
        renderDetail();
        await loadRelations(kind).catch(reportError);
      });
      tabs.append(button);
    }
  }

  function renderList() {
    relationList.replaceChildren();
    const relations = visibleRelations();
    if (!relations.length) {
      const empty = document.createElement("p");
      empty.className = "relation-empty";
      empty.textContent = "No indexed relations of this kind yet.";
      relationList.append(empty);
      return;
    }

    for (const relation of relations) {
      const button = document.createElement("button");
      button.className = `reason-card${relation.id === selectedRelationId ? " is-selected" : ""}`;
      button.type = "button";
      button.ariaPressed = String(relation.id === selectedRelationId);

      const title = document.createElement("span");
      title.className = "reason-card-title";
      title.textContent = relation.object.label;
      button.append(title);

      if (relation.object.description && relation.object.description !== relation.object.label) {
        const description = document.createElement("span");
        description.className = "reason-card-reason";
        description.textContent = relation.object.description;
        button.append(description);
      }

      button.addEventListener("click", () => {
        selectedRelationId = relation.id;
        renderList();
        renderDetail();
      });
      relationList.append(button);
    }
  }

  function renderDetail() {
    const relation = selectedRelation();
    if (!relation) {
      detailKind.textContent = "Relation";
      detailTitle.textContent = "Nothing indexed yet";
      detailIdentifiers.hidden = true;
      detailStatement.textContent = "This object has no indexed relations of this kind.";
      evidenceDetails.hidden = true;
      return;
    }

    detailKind.textContent = kindDetails(relation.object.kind).singular;
    detailTitle.replaceChildren();
    const link = document.createElement("a");
    link.href = objectHref(relation.object);
    link.textContent = relation.object.label;
    detailTitle.append(link);
    renderIdentifiers(detailIdentifiers, relation.object.identifiers || []);
    detailStatement.textContent = relation.statement || relation.object.description;

    const evidence = relation.evidence || [];
    evidenceDetails.hidden = false;
    evidenceSummary.textContent = evidence.length === 1 ? "1 span" : `${evidence.length} spans`;
    evidenceRows.replaceChildren();

    if (!evidence.length) {
      const row = document.createElement("tr");
      row.className = "relationship-evidence-empty";
      const cell = document.createElement("td");
      cell.colSpan = 2;
      cell.textContent = "This connection is grounded in accepted metadata.";
      row.append(cell);
      evidenceRows.append(row);
      return;
    }

    for (const item of evidence) {
      const row = document.createElement("tr");
      const spanCell = document.createElement("td");
      spanCell.textContent = item.span;
      const sourceCell = document.createElement("td");
      if (item.source?.path) {
        const sourceLink = document.createElement("a");
        sourceLink.className = "evidence-source-link";
        sourceLink.href = objectHref({ ...item.source, kind: "source_document" });
        sourceLink.textContent = item.source.label;
        sourceCell.append(sourceLink);
      } else {
        sourceCell.textContent = "No linked public source";
      }
      row.append(spanCell, sourceCell);
      evidenceRows.append(row);
    }
  }

  function renderRelations() {
    renderTabs();
    renderList();
    renderDetail();
  }

  async function loadRelations(kind) {
    const requestId = ++relationRequest;
    const items = [];
    let offset = 0;
    let total = 0;

    do {
      const url = new URL(`/api/objects${window.location.pathname}/relations`, window.location.origin);
      url.searchParams.set("kind", kind);
      url.searchParams.set("limit", "200");
      url.searchParams.set("offset", String(offset));
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error("The indexed relations are unavailable.");
      const page = await response.json();
      items.push(...page.items);
      total = page.total;
      offset += page.items.length;
      if (!page.items.length) break;
    } while (offset < total);

    if (requestId !== relationRequest || kind !== selectedKind) return;
    view.relations = items;
    selectedRelationId = items[0]?.id || "";
    status.hidden = true;
    renderRelations();
  }

  function initializeRelations() {
    const kinds = new Set(Object.keys(relationCounts));
    selectedKind = [...kinds].sort(
      (left, right) => kindDetails(left).order - kindDetails(right).order
    )[0] || "";
    selectedRelationId = "";

    renderTabs();
    relationList.textContent = selectedKind ? "Loading relations..." : "No indexed relations yet.";
    renderDetail();
    status.hidden = true;
    content.hidden = false;
  }

  function renderObject() {
    const object = view.object;
    document.title = `${object.label} | Scientific index | Sina Booeshaghi`;
    breadcrumb.textContent = object.label;
    breadcrumb.title = object.label;
    kindBreadcrumb.textContent = kindDetails(object.kind).breadcrumb;
    objectKind.textContent = kindDetails(object.kind).singular;
    objectTitle.textContent = object.label;
    objectDescription.textContent = object.description;
    objectDescription.hidden = !object.description;
    renderIdentifiers(objectIdentifiers, object.identifiers || []);
    relationCount.textContent = String(Object.values(relationCounts).reduce((sum, count) => sum + count, 0));
    kindCount.textContent = String(Object.keys(relationCounts).length);
    initializeRelations();
  }

  async function load() {
    if (content.dataset.objectCounts) {
      // The server supplied the record and its ordinary links. Start the optional
      // explorer only when opened; a failed request never hides those records.
      view = { relations: [] };
      relationCounts = JSON.parse(content.dataset.objectCounts);
      initializeRelations();
      const firstOpen = () => {
        if (!content.open) return;
        content.removeEventListener("toggle", firstOpen);
        if (selectedKind) loadRelations(selectedKind).catch(reportError);
      };
      content.addEventListener("toggle", firstOpen);
      return;
    }
    const response = await fetch(`/api/objects${window.location.pathname}`, { cache: "no-store" });
    if (response.status === 404) throw new Error("This object is not in the current index.");
    if (!response.ok) throw new Error("The object index is unavailable.");
    const payload = await response.json();
    view = { object: payload.object, relations: [] };
    relationCounts = payload.relation_counts;
    renderObject();
    if (selectedKind) await loadRelations(selectedKind);
  }

  function reportError(error) {
    status.classList.add("object-page-error");
    status.textContent = error.message;
    status.hidden = false;
  }

  load().catch(reportError);
})();

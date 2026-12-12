(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const byId = (id) => document.getElementById(id);
  let selectedReviewId = null;
  let inventoryPage = 1;
  let inventoryTotalPages = 0;
  let inventoryTotalCount = 0;
  let inventoryRequest = 0;
  let inventoryLoading = false;
  let inventorySearchTimer = null;
  const inventoryPageSize = 10;
  const statusNames = ["todo", "assigned", "in_progress", "in_review", "changes_requested", "approved"];

  async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    if (["POST", "PUT", "PATCH", "DELETE"].includes(options.method)) headers["X-CSRF-Token"] = csrf;
    const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || `Request failed (${response.status}).`);
    return body;
  }

  function setMessage(id, message, error = false) {
    const element = byId(id);
    element.textContent = message;
    element.classList.toggle("error-text", error);
  }

  async function loadStats() {
    try {
      const result = await api("/api/admin/stats");
      for (const status of statusNames) byId(`stat-${status}`).textContent = result.stats[status] || 0;
    } catch (error) {
      setMessage("review-list-message", error.message, true);
    }
  }

  function renderInventory(songs) {
    const list = byId("song-inventory");
    list.replaceChildren();
    for (const song of songs) {
      const row = document.createElement("div");
      row.className = "inventory-row";
      const title = document.createElement("span");
      title.className = "inventory-title";
      title.textContent = `${song.title || "(untitled)"} · #${song.song_id}`;
      const author = document.createElement("span");
      author.className = "inventory-author muted";
      author.textContent = song.author || "No author";
      const state = document.createElement("span");
      state.className = "inventory-status";
      state.textContent = song.status.replaceAll("_", " ");
      row.append(title, author, state);
      list.append(row);
    }
    if (!songs.length) {
      const empty = document.createElement("p");
      empty.className = "muted small";
      empty.textContent = "No songs match these filters.";
      list.append(empty);
    }
  }

  function updateInventoryPagination() {
    const visiblePageCount = Math.max(inventoryTotalPages, 1);
    byId("inventory-page").textContent =
      `Page ${inventoryPage} of ${visiblePageCount} · ${inventoryTotalCount} songs`;
    byId("inventory-previous").disabled = inventoryLoading || inventoryPage <= 1;
    byId("inventory-next").disabled =
      inventoryLoading || inventoryPage >= inventoryTotalPages;
  }

  async function loadInventory(page = inventoryPage) {
    const requestId = ++inventoryRequest;
    inventoryPage = page;
    inventoryLoading = true;
    updateInventoryPagination();
    setMessage("inventory-message", "Loading songs…");
    const query = new URLSearchParams({
      page: String(page),
      status: byId("inventory-status").value,
      q: byId("inventory-search").value.trim(),
    });
    try {
      const result = await api(`/api/admin/songs?${query.toString()}`);
      if (requestId !== inventoryRequest) return;
      inventoryPage = result.page;
      inventoryTotalPages = result.total_pages;
      inventoryTotalCount = result.total_count;
      renderInventory(result.songs);
      const start = result.total_count
        ? (result.page - 1) * inventoryPageSize + 1
        : 0;
      const end = Math.min(result.page * inventoryPageSize, result.total_count);
      setMessage(
        "inventory-message",
        result.total_count
          ? `Showing ${start}–${end} of ${result.total_count} songs`
          : "No songs match these filters."
      );
    } catch (error) {
      if (requestId === inventoryRequest) {
        setMessage("inventory-message", error.message, true);
      }
    } finally {
      if (requestId === inventoryRequest) {
        inventoryLoading = false;
        updateInventoryPagination();
      }
    }
  }

  async function loadReviews() {
    setMessage("review-list-message", "Loading submissions…");
    try {
      const result = await api("/api/admin/reviews");
      const list = byId("review-list");
      list.replaceChildren();
      if (!result.reviews.length) {
        setMessage("review-list-message", "No songs are waiting for review.");
        return;
      }
      setMessage("review-list-message", "");
      for (const review of result.reviews) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `review-item${review.review_id === selectedReviewId ? " active" : ""}`;
        const title = document.createElement("strong");
        title.textContent = review.title || `Song ${review.song_id}`;
        const meta = document.createElement("small");
        meta.textContent = `Editor ${review.editor_username} · ${new Date(review.submitted_at).toLocaleString()}`;
        button.append(title, meta);
        button.addEventListener("click", () => loadReview(review.review_id));
        list.append(button);
      }
    } catch (error) {
      setMessage("review-list-message", error.message, true);
    }
  }

  const maxDiffCells = 200000;

  function flattenContent(content) {
    return content.slides.flatMap((slide, slideIndex) =>
      slide.paragraphs.map((paragraph) => ({
        slideIndex,
        kind: paragraph.kind || "text",
        text: paragraph.text || "",
      }))
    );
  }

  function lcsMatches(left, right, key) {
    const cells = (left.length + 1) * (right.length + 1);
    if (cells > maxDiffCells) return null;

    const width = right.length + 1;
    const lengths = new Uint32Array(cells);
    for (let i = left.length - 1; i >= 0; i -= 1) {
      for (let j = right.length - 1; j >= 0; j -= 1) {
        const index = i * width + j;
        lengths[index] = key(left[i]) === key(right[j])
          ? lengths[(i + 1) * width + j + 1] + 1
          : Math.max(lengths[(i + 1) * width + j], lengths[index + 1]);
      }
    }

    const matches = [];
    let i = 0;
    let j = 0;
    while (i < left.length && j < right.length) {
      if (key(left[i]) === key(right[j])) {
        matches.push([i, j]);
        i += 1;
        j += 1;
      } else if (lengths[(i + 1) * width + j] >= lengths[i * width + j + 1]) {
        i += 1;
      } else {
        j += 1;
      }
    }
    return matches;
  }

  function alignDiff(left, right, key, shouldPair = () => true) {
    let prefix = 0;
    while (prefix < left.length && prefix < right.length &&
      key(left[prefix]) === key(right[prefix])) {
      prefix += 1;
    }

    let leftEnd = left.length;
    let rightEnd = right.length;
    while (leftEnd > prefix && rightEnd > prefix &&
      key(left[leftEnd - 1]) === key(right[rightEnd - 1])) {
      leftEnd -= 1;
      rightEnd -= 1;
    }

    const matches = [];
    for (let i = 0; i < prefix; i += 1) matches.push([i, i]);
    const middleLeft = left.slice(prefix, leftEnd);
    const middleRight = right.slice(prefix, rightEnd);
    const middleMatches = lcsMatches(middleLeft, middleRight, key);
    if (middleMatches) {
      for (const [i, j] of middleMatches) matches.push([i + prefix, j + prefix]);
    }

    const rows = [];
    let leftIndex = 0;
    let rightIndex = 0;
    const addGap = (leftLimit, rightLimit) => {
      const paired = Math.min(leftLimit - leftIndex, rightLimit - rightIndex);
      for (let i = 0; i < paired; i += 1) {
        const oldItem = left[leftIndex++];
        const newItem = right[rightIndex++];
        if (shouldPair(oldItem, newItem)) {
          rows.push({ left: oldItem, right: newItem, changed: true });
        } else {
          rows.push({ left: oldItem, right: null });
          rows.push({ left: null, right: newItem });
        }
      }
      while (leftIndex < leftLimit) rows.push({ left: left[leftIndex++], right: null });
      while (rightIndex < rightLimit) rows.push({ left: null, right: right[rightIndex++] });
    };

    if (!middleMatches) {
      for (let i = 0; i < prefix; i += 1) {
        rows.push({ left: left[i], right: right[i], changed: false });
      }
      leftIndex = prefix;
      rightIndex = prefix;
      addGap(leftEnd, rightEnd);
    } else {
      for (const [leftMatch, rightMatch] of matches) {
        addGap(leftMatch, rightMatch);
        rows.push({ left: left[leftMatch], right: right[rightMatch], changed: false });
        leftIndex = leftMatch + 1;
        rightIndex = rightMatch + 1;
      }
      addGap(leftEnd, rightEnd);
    }

    while (leftIndex < left.length && rightIndex < right.length) {
      rows.push({ left: left[leftIndex++], right: right[rightIndex++], changed: false });
    }
    while (leftIndex < left.length) rows.push({ left: left[leftIndex++], right: null });
    while (rightIndex < right.length) rows.push({ left: null, right: right[rightIndex++] });
    return rows;
  }

  function appendTextDiff(target, leftText, rightText, side) {
    const leftTokens = leftText.match(/\s+|[^\s]+/g) || [];
    const rightTokens = rightText.match(/\s+|[^\s]+/g) || [];
    const rows = alignDiff(leftTokens, rightTokens, (token) => token);
    for (const row of rows) {
      const token = row[side];
      if (token === null) continue;
      const span = document.createElement("span");
      span.textContent = token;
      if (row.left === null) span.className = "diff-added-text";
      else if (row.right === null) span.className = "diff-removed-text";
      else if (row.changed) span.className = "diff-changed-text";
      target.append(span);
    }
  }

  function appendDiffSide(target, rows, side) {
    target.replaceChildren();
    let previousSlide = null;
    for (const row of rows) {
      const paragraph = row[side];
      const line = document.createElement("p");
      line.className = "diff-line";
      if (!paragraph) {
        line.classList.add("diff-placeholder");
        line.setAttribute("aria-hidden", "true");
        line.textContent = "\u00a0";
        target.append(line);
        continue;
      }

      if (paragraph.slideIndex !== previousSlide) {
        const slideLabel = document.createElement("span");
        slideLabel.className = "diff-slide-label";
        slideLabel.textContent = `Slide ${paragraph.slideIndex + 1} · `;
        line.append(slideLabel);
        previousSlide = paragraph.slideIndex;
      }
      if (paragraph.kind === "label") line.classList.add("preview-label");

      if (row.changed) {
        line.classList.add("diff-changed");
        appendTextDiff(line, row.left.text, row.right.text, side);
      } else if (!row.left) {
        line.classList.add("diff-added");
        line.append(document.createTextNode(paragraph.text || "(empty)"));
      } else if (!row.right) {
        line.classList.add("diff-removed");
        line.append(document.createTextNode(paragraph.text || "(empty)"));
      } else {
        line.append(document.createTextNode(paragraph.text || "(empty)"));
      }
      target.append(line);
    }
  }

  function renderReviewDiff(original, submitted) {
    const left = flattenContent(original);
    const right = flattenContent(submitted);
    const rows = alignDiff(
      left,
      right,
      (paragraph) => `${paragraph.kind}\u0000${paragraph.text}`,
      (oldParagraph, newParagraph) => {
        if (oldParagraph.text === newParagraph.text) return true;
        const oldWords = oldParagraph.text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
        const newWords = newParagraph.text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
        if (!oldWords.length || !newWords.length) return false;
        const oldCounts = new Map();
        for (const word of oldWords) oldCounts.set(word, (oldCounts.get(word) || 0) + 1);
        let overlap = 0;
        for (const word of newWords) {
          const count = oldCounts.get(word) || 0;
          if (count) {
            overlap += 1;
            oldCounts.set(word, count - 1);
          }
        }
        return overlap / Math.max(oldWords.length, newWords.length) > 0.5;
      }
    );
    appendDiffSide(byId("review-original"), rows, "left");
    appendDiffSide(byId("review-submitted"), rows, "right");
  }

  async function loadReview(reviewId) {
    selectedReviewId = reviewId;
    try {
      const result = await api(`/api/admin/reviews/${reviewId}`);
      byId("review-empty").hidden = true;
      byId("review-content").hidden = false;
      byId("review-title").textContent = result.submitted.title || `Song ${result.song_id}`;
      byId("review-byline").textContent = `Song ${result.song_id} · Submitted by ${result.editor_username} · ${new Date(result.submitted_at).toLocaleString()}`;
      byId("review-title-input").value = result.submitted.title || "";
      byId("review-author-input").value = result.submitted.author || "";
      renderReviewDiff(result.original, result.submitted);
      byId("review-feedback").value = "";
      setMessage("review-message", "");
      await loadReviews();
    } catch (error) {
      setMessage("review-list-message", error.message, true);
    }
  }

  byId("save-review-metadata").addEventListener("click", async () => {
    if (!selectedReviewId) return;
    const button = byId("save-review-metadata");
    button.disabled = true;
    try {
      const saved = await api(`/api/admin/reviews/${selectedReviewId}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: byId("review-title-input").value,
          author: byId("review-author-input").value,
        }),
      });
      byId("review-title").textContent = saved.title;
      setMessage("review-message", "Review metadata saved.");
    } catch (error) {
      setMessage("review-message", error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  async function loadUsers() {
    try {
      const result = await api("/api/admin/users");
      const list = byId("users-list");
      list.replaceChildren();
      for (const user of result.users) {
        const row = document.createElement("div");
        row.className = "user-row";
        const label = document.createElement("span");
        label.textContent = `${user.role === "admin" ? "Admin" : "Editor"} ${user.username}`;
        const status = document.createElement("span");
        status.className = "muted";
        status.textContent = user.active ? "Active" : "Inactive";
        row.append(label, status);
        if (user.role === "editor") {
          const actions = document.createElement("div");
          actions.className = "user-actions";
          const activeButton = document.createElement("button");
          activeButton.type = "button";
          activeButton.className = "secondary";
          activeButton.textContent = user.active ? "Deactivate" : "Activate";
          activeButton.addEventListener("click", async () => {
            activeButton.disabled = true;
            try {
              await api(`/api/admin/users/${user.id}`, {
                method: "PATCH",
                body: JSON.stringify({ active: !user.active }),
              });
              await loadUsers();
            } catch (error) {
              setMessage("users-message", error.message, true);
              activeButton.disabled = false;
            }
          });
          const promoteButton = document.createElement("button");
          promoteButton.type = "button";
          promoteButton.className = "secondary";
          promoteButton.textContent = "Promote to admin";
          promoteButton.addEventListener("click", async () => {
            if (!window.confirm(`Promote ${user.username} to an administrator?`)) return;
            promoteButton.disabled = true;
            try {
              await api(`/api/admin/users/${user.id}/promote`, {
                method: "POST",
                body: JSON.stringify({}),
              });
              setMessage("users-message", `${user.username} is now an administrator.`);
              await loadUsers();
            } catch (error) {
              setMessage("users-message", error.message, true);
              promoteButton.disabled = false;
            }
          });
          actions.append(activeButton, promoteButton);
          row.append(actions);
        } else {
          row.append(document.createElement("span"));
        }
        list.append(row);
      }
      if (!result.users.length) setMessage("users-message", "No user accounts found.");
    } catch (error) {
      setMessage("users-message", error.message, true);
    }
  }

  async function loadAssignments() {
    try {
      const result = await api("/api/admin/assignments");
      const list = byId("assignment-list");
      list.replaceChildren();
      if (!result.assignments.length) {
        setMessage("assignment-message", "No active assignments.");
        return;
      }
      setMessage("assignment-message", "");
      for (const assignment of result.assignments) {
        const row = document.createElement("div");
        row.className = "user-row";
        const label = document.createElement("span");
        label.textContent = `${assignment.title || `Song ${assignment.song_id}`} · Editor ${assignment.editor_username} · ${assignment.status.replaceAll("_", " ")}`;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = "Release";
        button.addEventListener("click", async () => {
          if (!window.confirm("Release this song and permanently discard its saved draft?")) return;
          button.disabled = true;
          try {
            await api(`/api/admin/songs/${assignment.song_id}/release`, {
              method: "POST",
              body: JSON.stringify({ discard_draft: true }),
            });
            await Promise.all([loadAssignments(), loadStats()]);
          } catch (error) {
            setMessage("assignment-message", error.message, true);
            button.disabled = false;
          }
        });
        row.append(label, button);
        list.append(row);
      }
    } catch (error) {
      setMessage("assignment-message", error.message, true);
    }
  }

  byId("create-user-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      const result = await api("/api/admin/users", {
        method: "POST",
        body: JSON.stringify({
          username: data.get("username"),
          password: data.get("password"),
        }),
      });
      form.reset();
      setMessage("users-message", `Created editor account ${result.user.username}. Share the initial password securely.`);
      await loadUsers();
    } catch (error) {
      setMessage("users-message", error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  byId("approve-review").addEventListener("click", async () => {
    if (!selectedReviewId || !window.confirm("Approve this song and apply it to the EasyWorship databases?")) return;
    const button = byId("approve-review");
    button.disabled = true;
    try {
      await api(`/api/admin/reviews/${selectedReviewId}/approve`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      selectedReviewId = null;
      byId("review-content").hidden = true;
      byId("review-empty").hidden = false;
      setMessage("review-list-message", "Approved and applied to the EasyWorship databases.");
      await Promise.all([loadReviews(), loadStats()]);
      await loadInventory();
    } catch (error) {
      setMessage("review-message", error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  byId("request-changes").addEventListener("click", async () => {
    if (!selectedReviewId) return;
    const feedback = byId("review-feedback").value.trim();
    if (!feedback) {
      setMessage("review-message", "Add feedback before returning this song.", true);
      byId("review-feedback").focus();
      return;
    }
    const button = byId("request-changes");
    button.disabled = true;
    try {
      await api(`/api/admin/reviews/${selectedReviewId}/changes`, {
        method: "POST",
        body: JSON.stringify({ feedback }),
      });
      selectedReviewId = null;
      byId("review-content").hidden = true;
      byId("review-empty").hidden = false;
      setMessage("review-list-message", "Returned to the editor with feedback.");
      await Promise.all([loadReviews(), loadStats()]);
      await loadInventory();
    } catch (error) {
      setMessage("review-message", error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  byId("backup-databases").addEventListener("click", async () => {
    const button = byId("backup-databases");
    const message = byId("backup-message");
    button.disabled = true;
    message.hidden = false;
    setMessage("backup-message", "Creating database backup…");
    try {
      const result = await api("/api/admin/backups", {
        method: "POST",
        body: JSON.stringify({}),
      });
      setMessage("backup-message", `Backup created: ${result.backup}`);
    } catch (error) {
      setMessage("backup-message", error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  byId("refresh-reviews").addEventListener("click", () => {
    loadReviews();
    loadStats();
  });
  byId("refresh-assignments").addEventListener("click", loadAssignments);
  byId("inventory-search").addEventListener("input", () => {
    window.clearTimeout(inventorySearchTimer);
    inventorySearchTimer = window.setTimeout(() => loadInventory(1), 250);
  });
  byId("inventory-status").addEventListener("change", () => loadInventory(1));
  byId("inventory-previous").addEventListener("click", () => {
    if (inventoryPage > 1) loadInventory(inventoryPage - 1);
  });
  byId("inventory-next").addEventListener("click", () => {
    if (inventoryPage < inventoryTotalPages) loadInventory(inventoryPage + 1);
  });
  loadReviews();
  loadUsers();
  loadAssignments();
  loadStats();
  loadInventory();
})();

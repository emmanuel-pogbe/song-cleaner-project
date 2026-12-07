(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const byId = (id) => document.getElementById(id);
  let selectedReviewId = null;
  let inventory = [];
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

  function renderInventory() {
    const list = byId("song-inventory");
    const search = byId("inventory-search").value.trim().toLowerCase();
    const status = byId("inventory-status").value;
    const filtered = inventory.filter((song) =>
      (status === "all" || song.status === status) &&
      `${song.song_id} ${song.title} ${song.author}`.toLowerCase().includes(search)
    );
    list.replaceChildren();
    for (const song of filtered) {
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
    setMessage(
      "inventory-message",
      `${filtered.length} of ${inventory.length} songs`
    );
  }

  async function loadInventory() {
    try {
      const result = await api("/api/admin/songs");
      inventory = result.songs || [];
      renderInventory();
    } catch (error) {
      setMessage("inventory-message", error.message, true);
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
        meta.textContent = `Editor ${review.editor_login} · ${new Date(review.submitted_at).toLocaleString()}`;
        button.append(title, meta);
        button.addEventListener("click", () => loadReview(review.review_id));
        list.append(button);
      }
    } catch (error) {
      setMessage("review-list-message", error.message, true);
    }
  }

  function appendPreview(target, content) {
    target.replaceChildren();
    for (const [index, slide] of content.slides.entries()) {
      const section = document.createElement("div");
      section.className = "preview-slide";
      const header = document.createElement("strong");
      header.className = "muted small";
      header.textContent = `Slide ${index + 1}`;
      section.append(header);
      for (const paragraph of slide.paragraphs) {
        const line = document.createElement("p");
        line.textContent = paragraph.text || "(empty)";
        if (paragraph.kind === "label") line.className = "preview-label";
        section.append(line);
      }
      target.append(section);
    }
  }

  async function loadReview(reviewId) {
    selectedReviewId = reviewId;
    try {
      const result = await api(`/api/admin/reviews/${reviewId}`);
      byId("review-empty").hidden = true;
      byId("review-content").hidden = false;
      byId("review-title").textContent = result.submitted.title || `Song ${result.song_id}`;
      byId("review-byline").textContent = `Song ${result.song_id} · Submitted by ${result.editor_login} · ${new Date(result.submitted_at).toLocaleString()}`;
      byId("review-title-input").value = result.submitted.title || "";
      byId("review-author-input").value = result.submitted.author || "";
      appendPreview(byId("review-original"), result.original);
      appendPreview(byId("review-submitted"), result.submitted);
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
      for (const user of result.users.filter((item) => item.role === "editor")) {
        const row = document.createElement("div");
        row.className = "user-row";
        const label = document.createElement("span");
        label.textContent = `Editor ${user.login_number}`;
        const status = document.createElement("span");
        status.className = "muted";
        status.textContent = user.active ? "Active" : "Inactive";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = user.active ? "Deactivate" : "Activate";
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            await api(`/api/admin/users/${user.id}`, {
              method: "PATCH",
              body: JSON.stringify({ active: !user.active }),
            });
            await loadUsers();
          } catch (error) {
            setMessage("users-message", error.message, true);
            button.disabled = false;
          }
        });
        row.append(label, status, button);
        list.append(row);
      }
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
        label.textContent = `${assignment.title || `Song ${assignment.song_id}`} · Editor ${assignment.editor_login} · ${assignment.status.replaceAll("_", " ")}`;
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
          login_number: data.get("login_number"),
          password: data.get("password"),
        }),
      });
      form.reset();
      setMessage("users-message", `Created editor account ${result.user.login_number}. Share the initial password securely.`);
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

  byId("refresh-reviews").addEventListener("click", () => {
    loadReviews();
    loadStats();
  });
  byId("refresh-assignments").addEventListener("click", loadAssignments);
  byId("inventory-search").addEventListener("input", renderInventory);
  byId("inventory-status").addEventListener("change", renderInventory);
  loadReviews();
  loadUsers();
  loadAssignments();
  loadStats();
  loadInventory();
})();

(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const state = {
    songs: [],
    selectedSongId: null,
    version: 0,
    content: null,
    editable: false,
    claiming: false,
    undoStack: [],
    lastFocusedParagraphId: null,
    typingGroupActive: false,
    typingGroupTimer: null,
    selectUndoSnapshot: null,
  };
  const undoLimit = 100;
  const byId = (id) => document.getElementById(id);
  const statusLabels = {
    todo: "To do",
    assigned: "Assigned",
    in_progress: "In progress",
    in_review: "In review",
    changes_requested: "Changes requested",
    approved: "Approved",
  };
  const activeTodoStatuses = new Set(["assigned", "in_progress", "changes_requested"]);
  const makeId = () => window.crypto && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;

  async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    if (["POST", "PUT", "PATCH", "DELETE"].includes(options.method)) {
      headers["X-CSRF-Token"] = csrf;
    }
    const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || `Request failed (${response.status}).`);
    return body;
  }

  function showMessage(message, isError = false) {
    const target = byId("editor-message");
    target.textContent = message;
    target.classList.toggle("error-text", isError);
    byId("save-state").textContent = "";
  }

  function markDirty() {
    byId("save-state").textContent = "Unsaved changes";
  }

  function updateUndoButton() {
    byId("undo-edit").disabled = !state.editable || state.undoStack.length === 0;
  }

  function closeTypingGroup() {
    if (state.typingGroupTimer) window.clearTimeout(state.typingGroupTimer);
    state.typingGroupTimer = null;
    state.typingGroupActive = false;
  }

  function captureEditorSnapshot() {
    const active = document.activeElement;
    const row = active?.closest?.(".paragraph-row");
    const focus = row
      ? {
          paragraphId: row.dataset.paragraphId,
          control: active.tagName === "SELECT" ? "select" : "textarea",
          start: typeof active.selectionStart === "number" ? active.selectionStart : null,
          end: typeof active.selectionEnd === "number" ? active.selectionEnd : null,
        }
      : active?.id
        ? { id: active.id }
        : null;
    return {
      content: JSON.parse(JSON.stringify(readContentFromEditor())),
      focus,
    };
  }

  function appendUndoSnapshot(snapshot) {
    if (!state.editable) return;
    state.undoStack.push(snapshot);
    if (state.undoStack.length > undoLimit) state.undoStack.shift();
    updateUndoButton();
  }

  function recordUndo() {
    closeTypingGroup();
    appendUndoSnapshot(captureEditorSnapshot());
  }

  function beforeTextInput(event) {
    if (!state.editable || event.inputType?.startsWith("history")) return;
    if (!state.typingGroupActive) {
      appendUndoSnapshot(captureEditorSnapshot());
      state.typingGroupActive = true;
    }
    if (state.typingGroupTimer) window.clearTimeout(state.typingGroupTimer);
  }

  function afterTextInput() {
    if (!state.editable) return;
    if (state.typingGroupTimer) window.clearTimeout(state.typingGroupTimer);
    state.typingGroupTimer = window.setTimeout(closeTypingGroup, 700);
    markDirty();
  }

  function undoEdit() {
    closeTypingGroup();
    state.selectUndoSnapshot = null;
    const snapshot = state.undoStack.pop();
    if (!snapshot) {
      updateUndoButton();
      return;
    }
    state.content = snapshot.content;
    state.lastFocusedParagraphId = snapshot.focus?.paragraphId || null;
    byId("song-title").value = state.content.title;
    byId("song-author").value = state.content.author;
    byId("editor-title").textContent = state.content.title || "Untitled song";
    byId("detail-title").textContent = state.content.title || "Untitled song";
    byId("detail-author").textContent = state.content.author || "Author not listed";
    byId("detail-slides").textContent = String(state.content.slides.length);
    renderSlides(state.content);
    updateUndoButton();
    showMessage("Last edit undone.");
    markDirty();
    if (snapshot.focus) {
      window.requestAnimationFrame(() => {
        let target = snapshot.focus.id ? byId(snapshot.focus.id) : null;
        if (snapshot.focus.paragraphId) {
          const row = Array.from(
            byId("slides-editor").querySelectorAll(".paragraph-row")
          ).find((item) => item.dataset.paragraphId === snapshot.focus.paragraphId);
          target = row?.querySelector(snapshot.focus.control) || null;
        }
        if (!target || target.disabled) return;
        target.focus();
        if (
          Number.isInteger(snapshot.focus.start)
          && typeof target.setSelectionRange === "function"
        ) {
          target.setSelectionRange(snapshot.focus.start, snapshot.focus.end);
        }
      });
    }
  }

  function renderQueue() {
    updateWorkStats();
    const list = byId("queue-list");
    const search = byId("song-search").value.trim().toLowerCase();
    list.replaceChildren();
    const filtered = state.songs.filter((song) =>
      `${song.title} ${song.author} ${song.song_id}`.toLowerCase().includes(search)
    );
    if (!filtered.length) {
      const empty = document.createElement("p");
      empty.className = "muted small";
      empty.textContent = state.songs.length ? "No songs match your search." : "No assigned songs yet.";
      list.append(empty);
      return;
    }
    for (const song of filtered) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `queue-item${song.song_id === state.selectedSongId ? " active" : ""}`;
      const text = document.createElement("span");
      const title = document.createElement("span");
      title.className = "queue-title";
      title.textContent = song.title || `Song ${song.song_id}`;
      const author = document.createElement("span");
      author.className = "queue-author";
      author.textContent = song.author || statusLabels[song.status] || "";
      text.append(title, author);
      const dot = document.createElement("span");
      dot.className = `status-dot ${song.status}`;
      dot.setAttribute("aria-label", statusLabels[song.status] || song.status);
      button.append(text, dot);
      button.addEventListener("click", () => loadSong(song.song_id));
      list.append(button);
    }
  }

  function updateWorkStats() {
    const counts = { todo: 0, in_review: 0, approved: 0 };
    for (const song of state.songs) {
      if (activeTodoStatuses.has(song.status)) counts.todo += 1;
      else if (song.status === "in_review") counts.in_review += 1;
      else if (song.status === "approved") counts.approved += 1;
    }
    byId("todo-count").textContent = `${counts.todo} / 50`;
    byId("in-review-count").textContent = String(counts.in_review);
    byId("approved-count").textContent = String(counts.approved);
    const atLimit = counts.todo >= 50;
    byId("claim-limit-message").hidden = !atLimit;
    byId("claim-batch").disabled = state.claiming || atLimit;
  }

  async function refreshQueue() {
    byId("queue-message").textContent = "Loading your queue…";
    try {
      const result = await api("/api/my/songs");
      state.songs = result.songs || [];
      renderQueue();
      byId("queue-message").textContent = `${state.songs.length} assigned song${state.songs.length === 1 ? "" : "s"}`;
    } catch (error) {
      byId("queue-message").textContent = error.message;
    }
  }

  function createParagraphRow(paragraph, index) {
    const row = document.createElement("div");
    row.className = "paragraph-row";
    row.dataset.paragraphId = paragraph.id;
    const kind = document.createElement("select");
    kind.setAttribute("aria-label", "Paragraph type");
    for (const [value, label] of [["text", "Lyric line"], ["label", "Section label"]]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      kind.append(option);
    }
    kind.value = paragraph.kind;
    const textarea = document.createElement("textarea");
    textarea.value = paragraph.text;
    textarea.rows = Math.max(1, Math.min(4, paragraph.text.split("\n").length));
    textarea.setAttribute("aria-label", paragraph.kind === "label" ? "Section label text" : "Lyric text");
    const actions = document.createElement("div");
    actions.className = "paragraph-actions";
    const addSlideButton = document.createElement("button");
    addSlideButton.type = "button";
    addSlideButton.className = "add-slide-inline";
    addSlideButton.textContent = "＋ Slide";
    addSlideButton.title = "Add a slide below this slide";
    addSlideButton.setAttribute(
      "aria-label",
      "Add slide below this paragraph's slide"
    );
    addSlideButton.addEventListener("click", addSlide);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove-paragraph";
    remove.textContent = "×";
    remove.setAttribute("aria-label", "Remove paragraph");
    actions.append(addSlideButton, remove);
    kind.addEventListener("focus", () => {
      state.selectUndoSnapshot = captureEditorSnapshot();
    });
    kind.addEventListener("change", () => {
      if (state.selectUndoSnapshot) {
        closeTypingGroup();
        appendUndoSnapshot(state.selectUndoSnapshot);
      }
      state.selectUndoSnapshot = captureEditorSnapshot();
      paragraph.kind = kind.value;
      textarea.setAttribute("aria-label", kind.value === "label" ? "Section label text" : "Lyric text");
      markDirty();
    });
    kind.addEventListener("blur", () => { state.selectUndoSnapshot = null; });
    row.addEventListener("focusin", () => {
      state.lastFocusedParagraphId = paragraph.id;
    });
    textarea.addEventListener("beforeinput", beforeTextInput);
    textarea.addEventListener("input", afterTextInput);
    textarea.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      if (event.ctrlKey && !event.shiftKey) {
        event.preventDefault();
        addSlide();
      } else if (event.shiftKey && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        addParagraph("text");
      }
    });
    remove.addEventListener("click", () => {
      recordUndo();
      const current = readContentFromEditor();
      const slideIndex = Array.from(
        byId("slides-editor").querySelectorAll(".slide-card")
      ).indexOf(row.closest(".slide-card"));
      current.slides[slideIndex].paragraphs.splice(index, 1);
      if (!current.slides[slideIndex].paragraphs.length) {
        current.slides.splice(slideIndex, 1);
      }
      if (!current.slides.length) {
        current.slides.push({
          id: makeId(),
          paragraphs: [{ id: makeId(), kind: "text", text: "" }],
        });
      }
      state.content = current;
      renderSlides(current);
      markDirty();
    });
    row.append(kind, textarea, actions);
    return row;
  }

  function readContentFromEditor() {
    return {
      title: byId("song-title").value,
      author: byId("song-author").value,
      slides: Array.from(byId("slides-editor").querySelectorAll(".slide-card")).map((card) => ({
        id: card.dataset.slideId,
        paragraphs: Array.from(card.querySelectorAll(".paragraph-row")).map((row) => ({
          id: row.dataset.paragraphId,
          kind: row.querySelector("select").value,
          text: row.querySelector("textarea").value,
        })),
      })),
    };
  }

  function selectedParagraphLocation() {
    let row = document.activeElement?.closest?.(".paragraph-row");
    if (!row && state.lastFocusedParagraphId) {
      row = Array.from(
        byId("slides-editor").querySelectorAll(".paragraph-row")
      ).find((item) => item.dataset.paragraphId === state.lastFocusedParagraphId);
    }
    if (!row) return null;
    const cards = Array.from(byId("slides-editor").querySelectorAll(".slide-card"));
    const slideIndex = cards.indexOf(row.closest(".slide-card"));
    const paragraphIndex = Array.from(
      row.parentElement.querySelectorAll(".paragraph-row")
    ).indexOf(row);
    return slideIndex < 0 || paragraphIndex < 0
      ? null
      : { slideIndex, paragraphIndex };
  }

  function focusParagraph(paragraphId) {
    const row = Array.from(
      byId("slides-editor").querySelectorAll(".paragraph-row")
    ).find((item) => item.dataset.paragraphId === paragraphId);
    const textarea = row?.querySelector("textarea");
    if (textarea) textarea.focus();
  }

  function renderSlides(content) {
    const editor = byId("slides-editor");
    editor.replaceChildren();
    content.slides.forEach((slide, index) => {
      const card = document.createElement("section");
      card.className = "slide-card";
      card.dataset.slideId = slide.id;
      const header = document.createElement("div");
      header.className = "slide-card-head";
      const number = document.createElement("span");
      number.className = "slide-number";
      number.textContent = `SLIDE ${index + 1}`;
      const actions = document.createElement("div");
      actions.className = "slide-actions";
      for (const [label, delta, accessible] of [
        ["↑", -1, "Move slide up"],
        ["↓", 1, "Move slide down"],
      ]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.setAttribute("aria-label", accessible);
        button.disabled = !state.editable || index + delta < 0 || index + delta >= content.slides.length;
        button.addEventListener("click", () => {
          recordUndo();
          const current = readContentFromEditor();
          const [moved] = current.slides.splice(index, 1);
          current.slides.splice(index + delta, 0, moved);
          state.content = current;
          renderSlides(current);
          markDirty();
        });
        actions.append(button);
      }
      const removeSlide = document.createElement("button");
      removeSlide.type = "button";
      removeSlide.textContent = "Remove";
      removeSlide.setAttribute("aria-label", `Remove slide ${index + 1}`);
      removeSlide.disabled = !state.editable || content.slides.length === 1;
      removeSlide.addEventListener("click", () => {
        recordUndo();
        const current = readContentFromEditor();
        current.slides.splice(index, 1);
        state.content = current;
        renderSlides(current);
        markDirty();
      });
      actions.append(removeSlide);
      header.append(number, actions);
      const paragraphs = document.createElement("div");
      paragraphs.className = "paragraph-list";
      slide.paragraphs.forEach((paragraph, paragraphIndex) =>
        paragraphs.append(createParagraphRow(paragraph, paragraphIndex))
      );
      card.append(header, paragraphs);
      editor.append(card);
    });
    editor.querySelectorAll("input, select, textarea, button").forEach((control) => {
      if (control.id !== "add-line" && control.id !== "add-label" && control.id !== "add-slide") {
        control.disabled = !state.editable || control.disabled;
      }
    });
  }

  async function loadSong(songId) {
    showMessage("");
    try {
      const result = await api(`/api/songs/${songId}`);
      state.selectedSongId = songId;
      state.version = result.version;
      state.content = result.content;
      state.editable = ["assigned", "in_progress", "changes_requested"].includes(result.status);
      closeTypingGroup();
      state.undoStack = [];
      state.lastFocusedParagraphId = null;
      state.selectUndoSnapshot = null;
      updateUndoButton();
      byId("editor-empty").hidden = true;
      byId("editor-content").hidden = false;
      byId("empty-details").hidden = true;
      byId("song-details").hidden = false;
      byId("editor-title").textContent = result.content.title || `Song ${songId}`;
      byId("song-title").value = result.content.title;
      byId("song-author").value = result.content.author;
      byId("detail-title").textContent = result.content.title || `Song ${songId}`;
      byId("detail-author").textContent = result.content.author || "Author not listed";
      byId("detail-status").textContent = statusLabels[result.status] || result.status;
      const feedback = byId("detail-feedback");
      feedback.textContent = result.feedback ? `Admin says: ${result.feedback}` : "";
      feedback.hidden = !result.feedback;
      byId("detail-id").textContent = String(songId);
      byId("detail-slides").textContent = String(result.content.slides.length);
      byId("detail-progress").textContent = state.editable ? "Editing available" : "Read only";
      for (const id of ["song-title", "song-author", "add-line", "add-label", "add-slide", "save-draft", "submit-review"]) {
        byId(id).disabled = !state.editable;
      }
      renderSlides(result.content);
      renderQueue();
      if (!state.editable) showMessage("This song is locked while it is under review or has been approved.");
    } catch (error) {
      showMessage(error.message, true);
    }
  }

  function addParagraph(kind) {
    const location = selectedParagraphLocation();
    recordUndo();
    const current = readContentFromEditor();
    if (!current.slides.length) current.slides.push({ id: makeId(), paragraphs: [] });
    const paragraph = {
      id: makeId(),
      kind,
      text: "",
    };
    if (location && current.slides[location.slideIndex]) {
      current.slides[location.slideIndex].paragraphs.splice(
        location.paragraphIndex + 1,
        0,
        paragraph
      );
    } else {
      current.slides[current.slides.length - 1].paragraphs.push(paragraph);
    }
    state.content = current;
    renderSlides(current);
    markDirty();
    focusParagraph(paragraph.id);
  }

  function addSlide() {
    const location = selectedParagraphLocation();
    recordUndo();
    const current = byId("slides-editor").querySelector(".slide-card")
      ? readContentFromEditor()
      : { title: byId("song-title").value, author: byId("song-author").value, slides: [] };
    const slide = {
      id: makeId(),
      paragraphs: [{ id: makeId(), kind: "text", text: "" }],
    };
    const insertIndex = location
      ? location.slideIndex + 1
      : current.slides.length;
    current.slides.splice(insertIndex, 0, slide);
    state.content = current;
    renderSlides(current);
    markDirty();
    focusParagraph(slide.paragraphs[0].id);
  }

  async function saveDraft() {
    if (!state.selectedSongId) return null;
    const data = readContentFromEditor();
    if (!data.title.trim()) {
      showMessage("Enter a song title before saving.", true);
      byId("song-title").focus();
      return null;
    }
    const button = byId("save-draft");
    button.disabled = true;
    byId("submit-review").disabled = true;
    showMessage("Saving draft…");
    try {
      const result = await api(`/api/songs/${state.selectedSongId}/draft`, {
        method: "PUT",
        body: JSON.stringify({ ...data, version: state.version }),
      });
      state.version = result.version;
      state.content = result.content;
      byId("save-state").textContent = `Saved ${new Date(result.saved_at).toLocaleTimeString()}`;
      showMessage("Draft saved.");
      byId("detail-status").textContent = statusLabels.in_progress;
      byId("detail-feedback").hidden = true;
      byId("detail-progress").textContent = "Editing in progress";
      const song = state.songs.find((item) => item.song_id === state.selectedSongId);
      if (song) song.status = "in_progress";
      renderQueue();
      return result;
    } catch (error) {
      showMessage(error.message, true);
      return null;
    } finally {
      button.disabled = !state.editable;
      byId("submit-review").disabled = !state.editable;
    }
  }

  async function submitForReview() {
    const saved = await saveDraft();
    if (!saved) return;
    byId("submit-review").disabled = true;
    try {
      const result = await api(`/api/songs/${state.selectedSongId}/submit`, {
        method: "POST",
        body: JSON.stringify({ version: state.version }),
      });
      showMessage("Submitted for administrator review.");
      state.editable = false;
      updateUndoButton();
      byId("detail-status").textContent = statusLabels[result.status];
      byId("detail-progress").textContent = "Awaiting review";
      for (const id of ["song-title", "song-author", "add-line", "add-label", "add-slide", "save-draft", "submit-review"]) {
        byId(id).disabled = true;
      }
      const song = state.songs.find((item) => item.song_id === state.selectedSongId);
      if (song) song.status = result.status;
      renderQueue();
    } catch (error) {
      showMessage(error.message, true);
      byId("submit-review").disabled = !state.editable;
    }
  }

  byId("claim-batch").addEventListener("click", async () => {
    state.claiming = true;
    updateWorkStats();
    byId("queue-message").textContent = "Claiming songs…";
    try {
      const result = await api("/api/batches", {
        method: "POST",
        body: JSON.stringify({ size: Number(byId("batch-size").value) }),
      });
      await refreshQueue();
      byId("queue-message").textContent = `Claimed ${result.claimed_count} song${result.claimed_count === 1 ? "" : "s"}.`;
      if (result.songs.length) loadSong(result.songs[0].song_id);
    } catch (error) {
      const message = error.message;
      await refreshQueue();
      byId("queue-message").textContent = message;
    } finally {
      state.claiming = false;
      updateWorkStats();
    }
  });
  byId("refresh-queue").addEventListener("click", refreshQueue);
  byId("song-search").addEventListener("input", renderQueue);
  byId("add-line").addEventListener("click", () => addParagraph("text"));
  byId("add-label").addEventListener("click", () => addParagraph("label"));
  byId("add-slide").addEventListener("click", addSlide);
  byId("undo-edit").addEventListener("click", undoEdit);
  byId("editor-pane").addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z" && !event.shiftKey) {
      event.preventDefault();
      undoEdit();
    }
  });
  byId("save-draft").addEventListener("click", saveDraft);
  byId("submit-review").addEventListener("click", submitForReview);
  byId("song-title").addEventListener("beforeinput", beforeTextInput);
  byId("song-title").addEventListener("input", () => {
    byId("editor-title").textContent = byId("song-title").value || "Untitled song";
    byId("detail-title").textContent = byId("song-title").value || "Untitled song";
    afterTextInput();
  });
  byId("song-author").addEventListener("beforeinput", beforeTextInput);
  byId("song-author").addEventListener("input", () => {
    byId("detail-author").textContent = byId("song-author").value || "Author not listed";
    afterTextInput();
  });
  refreshQueue();
})();

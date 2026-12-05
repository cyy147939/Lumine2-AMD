(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const text = (id, value) => {
    const target = $(id);
    const label = value == null || value === "" ? "—" : String(value);
    if (target && target.textContent !== label) target.textContent = label;
  };
  const visible = (id, show) => { const element = $(id); if (element) element.hidden = !show; };
  const getGame = (id) => games.find((game) => game.id === id);
  const featured = () => {
    const builtins = games.filter((game) => game.builtin);
    const highlights = (builtins.length ? builtins : games).slice(0,3);
    const lastCustom = getGame(viewedCustomId);
    if (lastCustom && !lastCustom.builtin && !highlights.includes(lastCustom)) highlights.push(lastCustom);
    return highlights;
  };
  const currentHero = () => featured().find((game) => game.id === heroId) || featured()[0];
  const isTrained = (game) => Boolean(game && (game.trained || game.engine === "quest"));
  const savedCover = (game) => typeof game?.coverUrl === "string" && /^\/api\/covers\/[a-f0-9]{64}\.jpg$/.test(game.coverUrl) ? game.coverUrl : "";
  const art = (game) => savedCover(game) || (["justice", "wuxia", "urban"].includes(game?.art) ? "assets/" + game.art + ".svg" : "assets/custom.svg");
  const engineName = (game) => isTrained(game) ? "Main quest LoRA" : "General mode";
  const pageTitles = {overview:"Console", library:"Game library", logs:"Session log", models:"Models"};
  const subtitles = {library:"Select games and manage local settings.", logs:"View local controller actions and status.", models:"View local inference models, GPU and training results."};
  const colors = {click:"Click", wait:"Waiting", info:"Status", stop:"Stop", error:"Error"};
  const timeFormatter = new Intl.DateTimeFormat("en-US", {hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"});
  const el = (tag, className, value) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value != null) node.textContent = String(value);
    return node;
  };
  const on = (id, event, handler) => $(id)?.addEventListener(event, handler);
  let games = [], heroId = "", viewedCustomId = "", detailId = "", editingId = "", deleteId = "", logId = "";
  let page = "overview", activeGameId = "", toastTimer, pollTimer, polling = false, busy = false, formBusy = false;
  const pageSize = 12;
  let libraryPage = 1;
  let overviewSubtitle = "", lastConnection, globalSnapshot, globalReadVersion = 0, nextReadVersion = 0;
  let coverDraft, coverError = "", coverPending = null, coverVersion = 0;
  const states = new Map(), readVersions = new Map(), eventSignatures = new WeakMap(), notices = new Map();
  const backgroundPhases = {
    background_wait: {label:"Background standby · Resume on return", detail:"Session preserved. Return to the game to resume from a fresh frame."},
    background_observing: {label:"Background observation", detail:"Capturing the game in the background."},
    background_playing: {label:"Background guidance", detail:"Background guidance is active. Foreground-only actions wait until you return."},
  };
  const backgroundPhase = (s) => s && Object.hasOwn(backgroundPhases,s.phase) ? backgroundPhases[s.phase] : null;
  const waitingForeground = (s) => !backgroundPhase(s) && (s?.awaitingForeground || s?.phase === "waiting_foreground");
  const isSession = (s) => Boolean(s?.running || s?.awaitingGame || backgroundPhase(s) || waitingForeground(s) ||
    (s?.activeGameId === s?.gameId && s?.controllerBusy));
  const canLaunch = (s) => s?.launchAvailable ?? s?.canLaunch;

  async function api(path, method = "GET", payload) {
    const options = {method, credentials:"same-origin", cache:"no-store", headers:{Accept:"application/json"}};
    if (payload !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(payload);
    }
    options.signal = AbortSignal.timeout(method === "GET" ? 9000 : 20000);
    let response;
    try { response = await fetch(path, options); }
    catch (e) {
      if (e.name === "TimeoutError" || e.name === "AbortError") throw new Error("The local service timed out. Check the connection and session status.");
      throw new Error("Cannot connect. Open Start-Console.cmd on the game computer.");
    }
    let result;
    try { result = await response.json(); } catch { throw new Error("Local service returned an unreadable response."); }
    if (!response.ok || result?.error) throw new Error(String(result?.error || `Request failed(${response.status})`));
    return result;
  }

  function toast(message, error = false) {
    const box = $("toast");
    if (!box) return;
    const parent = [...document.querySelectorAll("dialog[open]")].at(-1) || document.body;
    if (box.parentNode !== parent) parent.append(box);
    box.textContent = message;
    box.dataset.type = error ? "error" : "info";
    box.hidden = false;
    box.classList.add("show", "visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      box.classList.remove("show", "visible");
      box.hidden = true;
    }, error ? 6200 : 3300);
  }

  function connection(ok) {
    text("localState", ok ? "Local service online" : "Local service offline");
    const dot = $("localDot");
    if (dot) {
      dot.dataset.state = ok ? "online" : "offline";
      dot.classList.toggle("offline", !ok);
    }
    if (lastConnection === true && !ok) toast("Disconnected from the local service. Reconnecting.", true);
    lastConnection = ok;
    drawActivity();
    visible("serviceNotice", !ok);
    if (!ok) {
      const localFile = location.protocol === "file:";
      text("serviceMessage", localFile ? "Connect this page to the console on the game computer." : "Disconnected. Open Start-Console.cmd on the game computer, then reconnect.");
      visible("localConsoleLink", localFile);
    }
  }

  function displayTime(value) {
    if (!value) return "—";
    const instant = new Date(value);
    return Number.isNaN(instant.getTime()) ? String(value) : timeFormatter.format(instant);
  }

  function latency(value) {
    return value != null && Number.isFinite(Number(value)) ? Number(value).toFixed(2) + " seconds" : "—";
  }

  function durationLabel(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return "—";
    const whole = Math.floor(seconds);
    const hours = Math.floor(whole / 3600);
    const minutes = Math.floor(whole % 3600 / 60);
    return (hours ? hours + " hr " : "") + (hours || minutes ? minutes + " min " : "") + whole % 60 + " seconds";
  }

  function drawDurations(durations, learning) {
    visible("durationPanel", Boolean(durations));
    if (!durations) return;
    text("supervisedDuration", durationLabel(durations.supervisedSeconds));
    text("guidedDuration", durationLabel(durations.guidedSeconds));
    visible("supervisedActive", lastConnection !== false && durations.supervisedActive === true);
    visible("guidedActive", lastConnection !== false && durations.guidedActive === true);
    visible("learningStatus", Boolean(learning?.enabled));
    if (learning?.enabled) {
      const counts = `${learning.cases ?? 0}  stalled cases · ${learning.reviewed ?? 0}  reviewed demonstrations`;
      const detail = learning.state === "error" ? learning.error : learning.training?.detail;
      text("learningStatus", ["Continuous learning", counts, detail].filter(Boolean).join(" · "));
    }
  }

  function backgroundLabel(capabilities) {
    return (capabilities.capture === true ? "Capture available" : "Capture unverified") + " · " +
      (capabilities.input === true ? "Selected inputs verified" : "Input unverified");
  }

  function activity() {
    if (lastConnection === false) return {kind:"offline", label:"Service offline", detail:"Connect to the local service to view live activity."};
    if (!globalSnapshot) return {kind:"loading", label:"Connecting", detail:"Reading local session status."};
    const indicator = globalSnapshot.activityIndicator;
    const currentBackground = backgroundPhase(globalSnapshot);
    if (currentBackground && globalSnapshot.gameId === activeGameId &&
        (!indicator || ["waiting","stalled","playing","observing"].includes(indicator.kind))) {
      return {...indicator, ...currentBackground, kind:globalSnapshot.phase, gameId:activeGameId};
    }
    if (indicator && typeof indicator.kind === "string" && typeof indicator.label === "string") return indicator;
    const s = activeGameId ? states.get(activeGameId) : globalSnapshot;
    if (s?.state === "paused") return {kind:"paused", label:"Paused", gameId:s.gameId, detail:s.statusMessage};
    if (activeGameId && (!s || !isSession(s))) return {kind:"loading", label:"Reading session", gameId:activeGameId};
    if (!isSession(s)) return {kind:"idle", label:"AI Idle", detail:"No active game session."};
    let kind = "loading", label = "Connecting model";
    if (s.phase === "stopping" || s.state === "stopping") { kind="stopping"; label="Stopping"; }
    else if (s.awaitingGame || s.phase === "waiting_game") { kind="waiting_game"; label="Waiting for game window"; }
    else if (backgroundPhase(s)) return {kind:s.phase, ...backgroundPhase(s), gameId:s.gameId};
    else if (waitingForeground(s)) { kind="waiting_foreground"; label="Waiting for game foreground"; }
    else if (s.running && (s.mode === "observe" || s.activeMode === "observe")) { kind="observing"; label="Observing"; }
    else if (s.phase === "waiting_action") { kind="waiting"; label="Waiting for frame change"; }
    else if (s.running && s.phase !== "starting" && s.state !== "starting") { kind="playing"; label="Automatic mode active"; }
    return {kind, label, gameId:s.gameId, detail:s.statusMessage};
  }

  function drawActivity() {
    const button = $("activityButton");
    if (!button) return;
    const a = activity();
    const game = getGame(a.gameId);
    const title = "Inspect AI Activity · " + a.label + (game ? " · " + game.name : "");
    for (const chip of [button, $("detailActivityButton")]) {
      chip.dataset.kind = a.kind;
      chip.setAttribute("aria-label", title);
    }
    text("activityLabel", a.label);
    text("detailActivityLabel", a.label);
    if (!$("activityDialog")?.open) return;
    const s = states.get(a.gameId);
    text("activityState", a.label);
    text("activityDetail", a.detail);
    visible("activityDetail", Boolean(a.detail));
    text("activityGame", game?.name || a.gameId);
    text("activityTiming", durationLabel(a.elapsedSeconds));
    visible("activityBackgroundRow", Boolean(s?.background));
    if (s?.background) {
      text("activityBackground", backgroundLabel(s.background));
      text("activityBackgroundHint", s.background.detail);
      visible("activityBackgroundHint", Boolean(s.background.detail));
    }
    const at = a.lastActionAt;
    const records = [...(s?.events || []), s?.lastClick];
    const action = at && records.find(e => e?.message && Date.parse(e.time) === Date.parse(at));
    let lastAction = null;
    if (at) lastAction = [displayTime(at), action?.message].filter(Boolean).join(" · ");
    else if (a.gameId && a.kind !== "idle" && globalSnapshot?.activityIndicator) lastAction = "No input executed in this session";
    else if (!globalSnapshot?.activityIndicator && s?.lastClick?.time) lastAction = "Recent click · " + displayTime(s.lastClick.time) + " · " + s.lastClick.message;
    text("activityLastAction", lastAction);
    const inference = Number.isFinite(s?.step) ? "Step " + s.step + " steps" : "";
    text("activityInference", [inference, Number.isFinite(s?.latency) ? latency(s.latency) : ""].filter(Boolean).join(" · "));
    visible("activityFooter", Boolean(game));
  }

  function useGlobalSnapshot(state, version) {
    if (version < globalReadVersion) return;
    globalReadVersion = version;
    globalSnapshot = state;
    activeGameId = state.activeGameId || "";
  }

  function status(state) {
    if (!state) return lastConnection === false ? "Connection interrupted" : "Reading";
    if (state.awaitingGame || state.phase === "waiting_game") return "Waiting for game window";
    if (backgroundPhase(state)) return backgroundPhase(state).label;
    if (waitingForeground(state)) return "Waiting for game foreground";
    if (state.phase === "stopping" || state.state === "stopping") return "Stopping";
    if (state.phase === "starting" || state.state === "starting") return "Connecting model";
    if (state.phase === "waiting_action") return state.mode === "observe" ? "Observing · Waiting for action" : "Waiting for game change";
    if (state.running) return state.mode === "observe" ? "Observing" : "Running";
    const translated = {ready:"Ready", stopped:"Stopped", error:"Session error", loading:"Loading",
      starting:"Starting", stopping:"Stopping", paused:"Paused", unavailable:"Unavailable", offline:"Disconnected"};
    if (translated[state.state]) return translated[state.state];
    if (typeof state.state === "string" && /[\u3400-\u9fff]/.test(state.state)) return state.state;
    if (!state.model) return "Setup required";
    if (state.engine === "quest" && !state.adapter) return "Adapter required";
    return state.gameOpen ? "Game is open" : "Ready to start";
  }

  function guidance(game, state) {
    if (lastConnection === false) return ["error", "Disconnected. Open Start-Console.cmd, then select Reconnect."];
    const notice = notices.get(game.id);
    if (notice?.kind === "pending" || notice?.kind === "error") return [notice.kind, notice.message];
    if (!state) return ["info", "Reading game window and model status…"];
    if (state.awaitingGame || state.phase === "waiting_game")
      return ["pending", state.statusMessage || "Waiting for the game window. Sign in through the launcher and enter the game; the console will connect automatically."];
    if (backgroundPhase(state))
      return [state.phase === "background_wait" ? "waiting" : "active", backgroundPhase(state).detail];
    if (waitingForeground(state))
      return ["pending", state.statusMessage || "Switch to the game to begin. Select Cancel waiting to end the session."];
    if (!isSession(state) && (state.controllerBusy || (activeGameId && activeGameId !== game.id))) {
      const active = getGame(activeGameId);
      return ["info", active ? "[" + active.name + "] session is running, Stop that session first." : "Another session is running. Stop it before starting this one."];
    }
    if (isSession(state)) {
      if (state.statusMessage) return ["active", state.statusMessage];
      if (!state.foreground && state.gameOpen && !state.background?.capture) return ["pending", "Waiting for a readable game frame. Return to the game to resume."];
      if (!state.step) return ["pending", "Connecting to the model. Waiting for the first result."];
      return ["active", state.mode === "observe" ? "Observing the game. Press F8 to stop." : "Controlling the game. Press F8 to stop and take over."];
    }
    if (notice?.action === "launch" && !state.gameOpen) return ["info", notice.message];
    if (notice?.action === "stop") return ["info", state.lastStopReason || notice.message];
    if (state.lastStopReason) return ["info", "Last session · " + state.lastStopReason];
    if (state.gameOpen) return ["info", state.foreground ? "Game window detected. Ready to start." : "Game window detected. Return to the game after starting."];
    if (canLaunch(state) === false) return ["info", "Open " + game.name + " manually. The console matches " + game.processName + "."];
    return ["info", "Open the game first, or start a session and wait for its window."];
  }

  function showFeedback(id, game, state, always = false) {
    const box = $(id);
    if (!box || !game) return;
    const [kind, message] = guidance(game,state);
    box.hidden = !always && !(notices.has(game.id) || isSession(state) || state?.lastStopReason);
    box.dataset.kind = kind;
    if (box.textContent !== message) box.textContent = message;
  }

  function openLabel(s) {
    if (s?.gameOpen) return "Game is open";
    if (s?.awaitingGame) return "Waiting for game window";
    return canLaunch(s) === false ? "Open game manually" : "Open game";
  }

  function setStartLabel(id, value) {
    const button = $(id);
    if (!button) return;
    const label = button.querySelector("[data-label]");
    if (label) label.textContent = value;
    else {
      const existing = [...button.childNodes].find((node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
      if (existing) existing.textContent = value;
      else button.append(document.createTextNode(value));
    }
    button.setAttribute("aria-label", value);
  }

  function drawHero() {
    const game = currentHero();
    if (!game) return;
    const state = states.get(game.id);
    const image = $("heroArt");
    if (image && image.getAttribute("src") !== art(game)) { image.src = art(game); image.alt = ""; }
    text("heroName", game.name);
    text("heroEnglish", game.englishName || game.category || "");
    text("heroMode", isTrained(game) ? "Quest tracking" : (game.category || "Game control"));
    text("heroDescription", isTrained(game) ? "Quest adapter" : "General model");
    const p = (n) => String(n).padStart(2, "0");
    const highlights = featured();
    text("heroIndex", p(highlights.indexOf(game) + 1) + " / " + p(highlights.length));
    ["heroPrev", "heroNext"].forEach((id) => { if ($(id)) $(id).disabled = highlights.length < 2; });
    const ownsSession = isSession(state);
    const other = !ownsSession && (state?.controllerBusy || (activeGameId && activeGameId !== game.id));
    setStartLabel("heroStart", ownsSession ? "View session" : other ? "View status" : "Start observation");
    if ($("heroStart")) $("heroStart").disabled = busy || lastConnection === false;
    setStartLabel("heroOpen",openLabel(state));
    if ($("heroOpen")) $("heroOpen").disabled = busy || Boolean(state?.gameOpen || ownsSession || other) || lastConnection === false;
    showFeedback("heroFeedback",game,state);
    if ($("heroDetails")) $("heroDetails").disabled = false;
    text("overviewEngine", state?.model ? state.model.replace(/\.gguf$/i,"") : "—");
    text("overviewGpu", state?.gpu);
    text("overviewLatency", latency(state?.latency));
    text("overviewStep", Number.isFinite(state?.step) ? state.step : "—");
    text("overviewState", status(state));
  }

  function makeCard(game) {
    const fragment = $("gameCardTemplate").content.cloneNode(true);
    const button = fragment.querySelector(".game-card");
    button.dataset.gameId = game.id;
    button.setAttribute("aria-label", "Inspect" + game.name);
    const img = button.querySelector(".card-image img") || button.querySelector("img.card-image") || button.querySelector("img");
    if (img) { img.src = !savedCover(game) && game.art === "justice" ? "assets/justice.svg" : art(game); img.alt = ""; }
    button.querySelector(".card-name").textContent = game.name;
    button.querySelector(".card-subtitle").textContent = [game.englishName, game.category].filter(Boolean).join(" · ") || engineName(game);
    const badge = button.querySelector(".card-badge");
    if (badge) {
      badge.textContent = isTrained(game) ? "Quest profile" : game.builtin ? "General model" : "Custom";
      badge.dataset.type = isTrained(game) ? "trained" : "general";
    }
    return fragment;
  }

  function empty(message) {
    return el("p", "empty-state", message);
  }

  function drawCategories() {
    const select = $("categoryFilter");
    if (!select) return;
    const previous = select.value;
    const names = [...new Set(games.map((g) => g.category?.trim()).filter(Boolean))]
      .sort((a,b) => a.localeCompare(b,"en-US"));
    select.replaceChildren(new Option("All categories", ""), ...names.map((name) => new Option(name,name)));
    select.value = names.includes(previous) ? previous : "";
  }

  function drawCards() {
    const overview = $("overviewGames");
    if (overview) overview.replaceChildren(...games.slice(0,3).map(makeCard));
    text("overviewCount", String(games.length).padStart(2, "0"));
    const query = ($("gameSearch")?.value || "").trim().toLocaleLowerCase();
    const filter = $("libraryFilter")?.value || "all";
    const category = $("categoryFilter")?.value || "";
    const filtered = games.filter((g) => {
      if (category && g.category?.trim() !== category) return false;
      if (filter === "custom" && g.builtin) return false;
      if (filter === "quest" && !isTrained(g)) return false;
      if (filter === "general" && isTrained(g)) return false;
      return [g.name, g.englishName, g.category, g.processName].some((v) => String(v || "").toLocaleLowerCase().includes(query));
    });
    const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
    libraryPage = Math.max(1, Math.min(libraryPage,pageCount));
    const shown = filtered.slice((libraryPage-1)*pageSize, libraryPage*pageSize);
    const container = $("libraryGames");
    if (container) container.replaceChildren(...(shown.length ? shown.map(makeCard) : [empty("No matching games.")]));
    text("libraryCount", filtered.length + " games");
    visible("libraryPager", pageCount > 1);
    text("libraryPage", libraryPage + " / " + pageCount);
    if ($("libraryPrev")) $("libraryPrev").disabled = libraryPage <= 1;
    if ($("libraryNext")) $("libraryNext").disabled = libraryPage >= pageCount;
  }

  function filterGames() { libraryPage = 1; drawCards(); }

  function turnLibraryPage(amount) {
    libraryPage += amount;
    drawCards();
    $("libraryGames")?.scrollIntoView({block:"start",behavior:"auto"});
  }

  function renderEvents(id, events, filter, limit) {
    const box = $(id);
    if (!box) return;
    const list = (events || []).filter((item) => filter === "all" || item.kind === filter)
      .slice().sort((a,b) => (Date.parse(b.time) || 0) - (Date.parse(a.time) || 0)).slice(0,limit);
    const fingerprint = JSON.stringify(list);
    if (eventSignatures.get(box) === fingerprint) return;
    eventSignatures.set(box, fingerprint);
    if (!list.length) {
      box.replaceChildren(el("li", "empty-state", filter === "all" ? "No session events yet" : "No matching events"));
      return;
    }
    box.replaceChildren(...list.map((event) => {
      const fragment = $("eventTemplate").content.cloneNode(true);
      const row = fragment.firstElementChild;
      const kind = Object.hasOwn(colors,event.kind) ? event.kind : "info";
      row.dataset.kind = kind;
      row.classList.add("event-" + kind);
      const icon = row.querySelector(".event-icon");
      if (icon) { icon.dataset.kind = kind; icon.setAttribute("aria-label", colors[kind]); }
      const message = row.querySelector(".event-label");
      message.textContent = event.message || colors[kind];
      message.title = message.textContent;
      const when = row.querySelector(".event-time");
      when.textContent = displayTime(event.time);
      if (when.tagName === "TIME" && event.time) when.dateTime = event.time;
      return fragment;
    }));
  }

  function modelCard(title, value, note) {
    const card = el("article", "model-card");
    card.append(el("div", "model-title", title), el("div", "model-value", value || "—"), el("p", "model-note", note));
    return card;
  }

  function drawModels() {
    const box = $("modelGrid");
    if (!box) return;
    const trained = games.find(isTrained) || currentHero();
    const s = states.get(trained?.id);
    const signature = JSON.stringify([s?.model,s?.gpu,s?.adapter,s?.training,lastConnection,trained?.id]);
    if (eventSignatures.get(box) === signature) return;
    eventSignatures.set(box, signature);
    const t = s?.training;
    const cards = [
      modelCard("Base model", s?.model || "Not read", "Local multimodal inference"),
      modelCard("GPU", s?.gpu || "Not read", "Local inference device"),
      modelCard("Quest adapter", s?.adapter || "Not read", trained?.name || "Training settings"),
    ];
    if (t) {
      for (const [key, title] of [["train", "Training replay"], ["test", "Held-out replay"]]) {
        const total = t[key + "Total"], base = t[key + "Base"], scenes = t[key + "Scenes"];
        const details = [];
        if (base != null) details.push(`Base model ${base} / ${total}`);
        if (scenes != null) details.push(`${scenes}  scenes`);
        cards.push(modelCard(title, `${t[key + "Fit"]} / ${total}`, details.join(" · ")));
      }
    }
    box.replaceChildren(...cards);
    text("modelSummary", t ? "Main quest click and wait decisions" : "Local inference configuration");
  }

  function drawDetail(resetMode = false) {
    const game = getGame(detailId);
    if (!game) return;
    const s = states.get(game.id), own = isSession(s);
    const other = !own && ((activeGameId && activeGameId !== game.id) || s?.controllerBusy);
    if ($("detailArt") && $("detailArt").getAttribute("src") !== art(game)) { $("detailArt").src = art(game); $("detailArt").alt = ""; }
    text("detailName", game.name);
    text("detailEnglish", game.englishName || game.category);
    text("detailBadge", engineName(game));
    text("detailStatus", status(s) + (s?.gameOpen && s.foreground ? " · Foreground" : ""));
    text("detailProcess", game.processName);
    text("detailGoal", game.goal);
    text("detailEngine", (s?.model || "Lumine 2") + (isTrained(game) ? " + Main quest LoRA" : ""));
    const record = Number.isFinite(s?.step) ? `Step ${s.step} · ${latency(s.latency)}` : "";
    text("detailInference", waitingForeground(s) ? "Switch to the game to begin inference" : record ? (own ? "This session " : "Recent ") + record : own ? "Waiting for first frame result" : "No inference events yet");
    visible("detailBackgroundRow", Boolean(s?.background));
    if (s?.background) {
      text("detailBackground", backgroundLabel(s.background));
      text("detailBackgroundHint", s.background.detail);
      visible("detailBackgroundHint", Boolean(s.background.detail));
    }
    const mode = $("detailMode");
    if (mode) {
      if (own && ["auto","observe"].includes(s.mode)) mode.value = s.mode;
      else if (own && ["auto","observe"].includes(s.activeMode)) mode.value = s.activeMode;
      else if (resetMode) mode.value = "observe";
      mode.disabled = busy || own;
    }
    const routeMode = $("storyRouteMode");
    const supportsRoutes = typeof s?.autoStoryRoutes === "boolean";
    visible("storyRouteSetting", supportsRoutes);
    if (routeMode && supportsRoutes) {
      routeMode.value = s.autoStoryRoutes ? "auto" : "manual";
      routeMode.disabled = busy || own || lastConnection === false;
    }
    const start = $("detailStart"), stop = $("detailStop");
    if (start) {
      start.disabled = busy || !s || own || Boolean(other) || lastConnection === false;
      setStartLabel("detailStart", own ? status(s) : other ? "Another session is active" : mode?.value === "auto" ? "Start AI Input" : "Start AI Observe");
    }
    if (stop) {
      stop.hidden = !own;
      stop.disabled = busy || !own || s.canStop === false || s?.phase === "stopping";
      setStartLabel("detailStop", own && s.canStop === false ? "Press F8 Stop" : s?.awaitingGame || waitingForeground(s) ? "Cancel waiting" : "Stop session");
    }
    setStartLabel("detailOpen",openLabel(s));
    $("detailOpen").disabled = busy || Boolean(own || other || s?.gameOpen) || lastConnection === false;
    const modeSummary = mode?.value === "observe" ? "Observation mode analyzes frames and suggests actions." : "Automatic mode sends keyboard and mouse input to the game.";
    text("modeHint", modeSummary + " " + (s?.background ? "Return to the game to resume the session. " : "Keep the game in the foreground. ") + "Press F8 to stop.");
    showFeedback("detailFeedback",game,s,true);
    visible("detailEdit", !game.builtin);
    visible("detailRemove", !game.builtin);
    for (const id of ["detailEdit","detailRemove"]) if ($(id)) $(id).disabled = Boolean(own || busy);
  }

  function renderState() {
    drawActivity();
    drawHero();
    if ($("gameDialog")?.open) drawDetail();
    if (page === "models") drawModels();
    if (page === "overview") renderEvents("recentEvents", states.get(currentHero()?.id)?.events, "all", 3);
    if (page === "logs") {
      const s = states.get(logId);
      drawDurations(s?.durations, s?.continuousLearning);
      let events = s?.events || [];
      if (s?.lastClick?.time && !events.some((e) => e.time === s.lastClick.time && e.kind === "click")) {
        events = [...events, {...s.lastClick, kind:"click"}];
      }
      renderEvents("logList", events, $("logKind")?.value || "all", 250);
    }
  }

  async function readState(id) {
    if (!id) return;
    const version = ++nextReadVersion;
    readVersions.set(id, version);
    const state = await api("/api/state?gameId=" + encodeURIComponent(id));
    if (readVersions.get(id) !== version || !getGame(id)) return;
    states.set(id, state);
    useGlobalSnapshot(state, version);
    connection(true);
  }

  async function refresh() {
    if (polling) return;
    polling = true;
    const ids = new Set([currentHero()?.id, globalSnapshot?.activityIndicator?.gameId || activeGameId]);
    if ($("gameDialog")?.open) ids.add(detailId);
    if (page === "logs") ids.add(logId);
    if (page === "models") ids.add(games.find(isTrained)?.id);
    try {
      const results = await Promise.allSettled([...ids].filter(Boolean).map(readState));
      if (results.length && results.every((r) => r.status === "rejected")) connection(false);
      renderState();
    } finally { polling = false; }
  }

  function drawLogSelect() {
    const select = $("logGame");
    if (!getGame(logId)) logId = currentHero()?.id || "";
    if (select) {
      select.replaceChildren(...games.map((g) => new Option(g.name, g.id)));
      select.value = logId;
    }
  }

  async function catalog() {
    const result = await api("/api/games");
    games = Array.isArray(result.games) ? result.games : [];
    if (!getGame(heroId)) heroId = games[0]?.id || "";
    drawCategories(); drawCards(); drawLogSelect(); renderState();
  }

  function mobile(open) {
    $("sidebar")?.classList.toggle("open", open);
    $("sidebar")?.classList.toggle("is-open", open);
    if ($("scrim")) { $("scrim").hidden = !open; $("scrim").classList.toggle("open",open); }
    $("mobileMenu")?.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("nav-open",open);
  }

  function navigate(name, updateHash = true) {
    page = Object.hasOwn(pageTitles,name) ? name : "overview";
    document.querySelectorAll("[data-page]").forEach((p) => {
      p.hidden = p.dataset.page !== page;
      p.classList.toggle("hidden",p.hidden);
    });
    document.querySelectorAll("[data-nav]").forEach((link) => {
      const active = link.dataset.nav === page;
      if (link.closest("#sidebar, nav")) {
        link.classList.toggle("active",active); link.classList.toggle("is-active",active);
        if (active) link.setAttribute("aria-current","page"); else link.removeAttribute("aria-current");
      }
    });
    text("pageTitle", pageTitles[page]); text("breadcrumbPage", pageTitles[page]);
    text("pageSubtitle", page === "overview" ? overviewSubtitle : subtitles[page]);
    if (updateHash && location.hash !== "#" + page) location.hash = page;
    if (page === "logs") drawLogSelect();
    mobile(false); renderState(); void refresh();
  }

  function openDialog(id) {
    const dialog = $(id);
    if (dialog && !dialog.open) dialog.showModal();
  }
  async function showDetail(id) {
    const game = getGame(id);
    if (!game) return;
    if (!game.builtin) viewedCustomId = game.id;
    heroId = game.id;
    detailId = id; drawHero(); drawDetail(true); openDialog("gameDialog");
    try { await readState(id); if (detailId === id) drawDetail(); } catch (e) { toast(e.message,true); }
  }
  function cycle(direction) {
    const highlights = featured();
    if (!highlights.length) return;
    const current = Math.max(0,highlights.findIndex((g) => g.id === heroId));
    heroId = highlights[(current + direction + highlights.length) % highlights.length].id;
    renderState();
    void readState(heroId).then(renderState).catch(() => connection(false));
  }

  async function command(game, action, mode) {
    if (!game || busy) return;
    if (action === "launch" && canLaunch(states.get(game.id)) === false) {
      notices.set(game.id, {kind:"info",action:"launch",message:`Open ${game.name} through its launcher, then start the session. Expected process: ${game.processName}.`});
      renderState();
      return;
    }
    const pending = {start:"Connecting game window and model…",stop:"Stopping session…",launch:"Opening game…"};
    notices.set(game.id, {kind:"pending",action,message:pending[action]});
    busy = true;
    renderState();
    try {
      const state = await api("/api/" + action,"POST",action === "start" ? {gameId:game.id,mode} : {gameId:game.id});
      if (state.gameId === game.id) {
        // A poll sent before this action may still be pending; only newer reads can replace its result.
        const version = ++nextReadVersion;
        readVersions.set(game.id, version);
        states.set(game.id, state);
        useGlobalSnapshot(state, version);
        connection(true);
      } else {
        await readState(game.id);
      }
      const accepted = action === "launch" ? "Game launch requested.Sign in through the launcher and enter the game." :
        action === "stop" ? "Stop request sent." : "Launch request received, Waiting for game frame.";
      notices.set(game.id, {kind:"info",action,message:state.statusMessage || accepted});
    } catch (e) {
      notices.set(game.id, {kind:"error",action,message:e.message});
      renderState();
      try { await readState(game.id); } catch { connection(false); }
    } finally { busy = false; renderState(); }
  }

  const coverHelp = "Supports JPG, PNG, WebP; Automatically cropped to 16:9.";
  function showCoverDraft(message = coverHelp) {
    const old = savedCover(getGame(editingId));
    const src = coverDraft === undefined ? old : coverDraft;
    const img = $("coverPreview");
    if (img) {
      if (src) { img.src = src; img.hidden = false; img.alt = "Custom game cover preview"; }
      else { img.removeAttribute("src"); img.hidden = true; }
    }
    const remove = $("removeCover");
    if (remove) { remove.disabled = !src && !coverError && !coverPending; remove.hidden = remove.disabled; }
    const hint = $("coverHint");
    if (hint) { hint.textContent = message; hint.dataset.state = coverError ? "error" : "info"; }
  }

  function asDataURL(blob) {
    return new Promise((resolve,reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("Cannot read cover file, Select again."));
      reader.readAsDataURL(blob);
    });
  }

  async function encodeCover(file) {
    const sig = new Uint8Array(await file.slice(0,12).arrayBuffer());
    const at = (n,...bytes) => bytes.every((b,i) => sig[n+i] === b);
    const jpeg = at(0,0xff,0xd8,0xff), png = at(0,0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a);
    const webp = at(0,82,73,70,70) && at(8,87,69,66,80);
    if (!jpeg && !png && !webp) throw new Error("Select a JPG, PNG, or WebP image.");
    const image = new Image();
    const url = URL.createObjectURL(file);
    try {
      image.src = url;
      try { await image.decode(); } catch { throw new Error("Cannot decode this image. The file may be damaged."); }
      const w = image.naturalWidth, h = image.naturalHeight;
      if (!w || !h) throw new Error("Image dimensions are unreadable.");
      const cropW = Math.min(w,h*16/9), cropH = cropW*9/16;
      const canvas = document.createElement("canvas");
      canvas.width = 960; canvas.height = 540;
      const context = canvas.getContext("2d", {alpha:false});
      if (!context) throw new Error("The browser cannot process this image. Try another file.");
      context.fillStyle = "#181824"; context.fillRect(0,0,960,540);
      context.imageSmoothingQuality = "high";
      context.drawImage(image,(w-cropW)/2,(h-cropH)/2,cropW,cropH,0,0,960,540);
      for (const quality of [.87,.75,.60,.42]) {
        const blob = await new Promise((resolve) => canvas.toBlob(resolve,"image/jpeg",quality));
        if (!blob) throw new Error("The browser could not create a JPEG cover. Try another image.");
        if (blob.size <= 400*1024) return asDataURL(blob);
      }
      throw new Error("The compressed image is still too large. Crop it and try again.");
    } finally { URL.revokeObjectURL(url); }
  }

  function chooseCover() {
    const file = $("inputCover")?.files[0];
    if (!file || formBusy) return;
    const version = ++coverVersion;
    coverError = "";
    const task = encodeCover(file);
    coverPending = task;
    showCoverDraft("Processing cover…");
    task.then((data) => {
      if (version !== coverVersion) return;
      coverDraft=data; coverPending=null; showCoverDraft("Cover ready, Applies after saving.");
    }).catch((error) => {
      if (version !== coverVersion) return;
      coverPending=null; coverError=error.message || "Cover processing failed.";
      showCoverDraft(coverError);
    });
  }

  function clearCover(event) {
    event.preventDefault();
    if (formBusy) return;
    ++coverVersion;
    coverPending=null; coverError=""; coverDraft=null;
    if ($("inputCover")) $("inputCover").value="";
    if ($("formError")) { $("formError").textContent=""; $("formError").hidden=true; }
    showCoverDraft();
  }

  function formFor(game) {
    if (game?.builtin || formBusy) return;
    editingId = game?.id || "";
    text("formTitle", game ? "Edit game" : "Add game");
    const values = {inputName:"name", inputEnglish:"englishName", inputCategory:"category", inputProcess:"processName", inputGoal:"goal"};
    $("gameForm")?.reset();
    ++coverVersion; coverDraft=undefined; coverPending=null; coverError="";
    if ($("inputCover")) { $("inputCover").value=""; $("inputCover").accept="image/jpeg,image/png,image/webp"; }
    showCoverDraft();
    for (const [id,key] of Object.entries(values)) {
      const input = $(id);
      if (input && (game || input.tagName !== "SELECT")) input.value = game?.[key] || "";
    }
    if ($("formError")) { $("formError").textContent=""; $("formError").hidden = true; }
    openDialog("editDialog");
    $("inputName")?.focus();
  }

  async function saveGame(event) {
    event.preventDefault();
    if (formBusy || !$("gameForm").reportValidity()) return;
    const body = {name:$("inputName").value.trim(),englishName:$("inputEnglish")?.value.trim() || "",
      category:$("inputCategory").value.trim(),processName:$("inputProcess").value.trim(),goal:$("inputGoal").value.trim()};
    formBusy = true;
    const version = coverVersion;
    const submit = $("gameForm").querySelector('[type="submit"]');
    if (submit) submit.disabled = true;
    try {
      if (coverPending) await coverPending;
      if (!$("editDialog").open || version !== coverVersion) return;
      if (coverError) throw new Error(coverError);
      if (coverDraft !== undefined) body.coverData = coverDraft;
      const editing = Boolean(editingId);
      const saved = await api(editing ? "/api/games/"+encodeURIComponent(editingId) : "/api/games",editing ? "PUT" : "POST",body);
      await catalog();
      $("editDialog").close();
      if (editing && detailId === editingId) drawDetail();
      else if (!editing) {
        if ($("libraryFilter")) $("libraryFilter").value = "all";
        if ($("categoryFilter")) $("categoryFilter").value = "";
        if ($("gameSearch")) $("gameSearch").value = "";
        const index = games.findIndex((g) => g.id === saved.game?.id);
        libraryPage = index < 0 ? 1 : Math.floor(index / pageSize) + 1;
        drawCards(); navigate("library");
      }
      toast(editing ? "Game profile saved" : "Game added");
    } catch (e) {
      if ($("formError")) { $("formError").textContent=e.message; $("formError").hidden=false; }
      else toast(e.message,true);
    } finally { formBusy = false; if (submit) submit.disabled=false; }
  }

  async function removeGame() {
    const game = getGame(deleteId);
    if (!game || game.builtin || formBusy) return;
    formBusy = true; $("confirmDelete").disabled = true;
    try {
      await api("/api/games/"+encodeURIComponent(game.id),"DELETE");
      states.delete(game.id); $("confirmDialog").close(); $("gameDialog")?.close();
      await catalog(); toast("Game profile removed");
    } catch (e) { toast(e.message,true); }
    finally { formBusy=false; $("confirmDelete").disabled=false; }
  }

  function search() {
    navigate("library");
    $("gameSearch")?.focus(); $("gameSearch")?.select();
  }

  async function init() {
    overviewSubtitle = $("pageSubtitle")?.textContent || "Manage local games and inference sessions.";
    document.addEventListener("click",(event) => {
      const target = event.target.closest("[data-close], [data-nav], [data-add-game], [data-game-id]");
      if (!target) return;
      if (target.hasAttribute("data-close")) { event.preventDefault(); target.closest("dialog")?.close(); }
      else if (target.hasAttribute("data-nav")) { event.preventDefault(); navigate(target.dataset.nav); }
      else if (target.hasAttribute("data-add-game")) { event.preventDefault(); formFor(null); }
      else if (target.dataset.gameId) void showDetail(target.dataset.gameId);
    });
    on("heroPrev","click",() => cycle(-1)); on("heroNext","click",() => cycle(1));
    for (const id of ["activityButton","detailActivityButton"]) {
      on(id,"click",() => { openDialog("activityDialog"); drawActivity(); void refresh(); });
    }
    on("activitySession","click",() => {
      const id = activity().gameId;
      if (!getGame(id)) return;
      $("activityDialog").close();
      void showDetail(id);
    });
    on("heroStart","click",() => {
      const game = currentHero();
      if (!game) { connection(false); return; }
      const state = states.get(game.id);
      if (activeGameId && activeGameId !== game.id && getGame(activeGameId)) return void showDetail(activeGameId);
      if (!state || isSession(state) || state.controllerBusy) return void showDetail(game.id);
      void command(game,"start","observe");
    });
    on("heroOpen","click",() => { const game = currentHero(); if (game) void command(game,"launch"); else connection(false); });
    on("heroDetails","click",() => { if (currentHero()) void showDetail(currentHero().id); });
    on("detailOpen","click",() => void command(getGame(detailId),"launch"));
    on("detailMode","change",() => drawDetail());
    on("storyRouteMode", "change", async () => {
      const id = detailId, control = $("storyRouteMode");
      const autoStoryRoutes = control.value === "auto";
      busy = true;
      drawDetail();
      try {
        await api("/api/games/" + encodeURIComponent(id) + "/story-routes", "PUT", {autoStoryRoutes});
        await readState(id);
        toast("Story route preference saved");
      } catch (e) { toast(e.message, true); }
      finally { busy = false; renderState(); }
    });
    on("detailStart","click",() => void command(getGame(detailId),"start",$("detailMode").value === "auto" ? "auto" : "observe"));
    on("detailStop","click",() => void command(getGame(detailId),"stop"));
    on("retryService","click",async () => {
      const button = $("retryService");
      button.disabled = true;
      text("serviceMessage","Reconnecting local service…");
      try { await catalog(); await refresh(); }
      catch { connection(false); }
      finally { button.disabled = false; }
    });
    on("detailEdit","click",() => formFor(getGame(detailId)));
    on("detailRemove","click",() => {
      const game = getGame(detailId);
      if (!game || game.builtin) return;
      deleteId = game.id; text("confirmName",game.name); openDialog("confirmDialog");
    });
    on("confirmDelete","click",removeGame); on("gameForm","submit",saveGame);
    on("inputCover","change",chooseCover); on("removeCover","click",clearCover);
    on("editDialog","close",() => { ++coverVersion; coverPending=null; coverDraft=undefined; coverError=""; });
    on("gameSearch","input",filterGames); on("libraryFilter","change",filterGames); on("categoryFilter","change",filterGames);
    on("libraryPrev","click",() => turnLibraryPage(-1)); on("libraryNext","click",() => turnLibraryPage(1));
    on("logGame","change",() => { logId=$("logGame").value; renderState(); void refresh(); });
    on("logKind","change",renderState); on("headerSearch","click",search);
    on("mobileMenu","click",() => mobile($("mobileMenu").getAttribute("aria-expanded") !== "true"));
    on("scrim","click",() => mobile(false));
    window.addEventListener("hashchange",() => navigate(location.hash.slice(1),false));
    document.addEventListener("keydown",(e) => {
      if (e.key === "Escape") { mobile(false); return; }
      if (document.querySelector("dialog[open]")) return;
      const editing = e.target.closest("input,textarea,select,[contenteditable=true]");
      if ((e.key === "/" && !editing) || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k")) {
        e.preventDefault(); search();
      }
    });
    const clock = () => text("clock", timeFormatter.format(new Date()));
    clock(); setInterval(clock,1000);
    navigate(location.hash.slice(1),false);
    async function tick() {
      try {
        if (!games.length) await catalog();
        await refresh();
      } catch (e) { connection(false); if (!games.length && !pollTimer) toast(e.message,true); }
      finally { pollTimer=setTimeout(tick,document.hidden ? 5500 : 2200); }
    }
    document.addEventListener("visibilitychange",() => { if (!document.hidden) void refresh(); });
    await tick();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded",init,{once:true});
  else void init();
})();

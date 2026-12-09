// Exam presence page (EI_1). Everything after the first load happens through AJAX calls
// to this service's REST API. Behind the Proxy, BASE is "/presence".
"use strict";

const BASE = document.body.dataset.base || "";
const $ = (id) => document.getElementById(id);

const state = { examId: null, students: [], scanner: null };

// ---------------------------------------------------------------------------
// REST calls
// ---------------------------------------------------------------------------

async function api(path, options = {}) {
  const resp = await fetch(`${BASE}/api/${path}`, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    ...options,
  });
  if (resp.status === 204) return null;
  const type = resp.headers.get("Content-Type") || "";
  if (!type.includes("application/json")) {
    // The Proxy answered with an HTML page: the login page (session expired) or an error.
    throw new Error(resp.redirected || resp.ok
      ? "Your session has expired. Reload the page and log in again."
      : `The server answered ${resp.status}.`);
  }
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || `The server answered ${resp.status}.`);
  return data;
}

// ---------------------------------------------------------------------------
// Messages
// ---------------------------------------------------------------------------

function showMessage(text, ok) {
  const box = $("message");
  box.textContent = text;
  box.className = `message ${ok ? "ok" : "error"}`;
  box.hidden = false;
  if (ok && navigator.vibrate) navigator.vibrate(80);
}

function hideMessage() { $("message").hidden = true; }

// ---------------------------------------------------------------------------
// Exams
// ---------------------------------------------------------------------------

async function loadExams() {
  const select = $("exam");
  try {
    const exams = await api("exams");
    select.innerHTML = "";
    select.append(new Option(exams.length ? "Choose an exam" : "No exams scheduled", ""));
    for (const exam of exams) {
      const label = `#${exam.id} · ${exam.course} · ${exam.date}` +
        (exam.printed ? ` (${exam.registered}/${exam.n_students})` : " (sheets not printed)");
      const option = new Option(label, exam.id);
      option.disabled = !exam.printed;
      select.append(option);
    }
    const saved = localStorage.getItem("presence.exam");
    if (saved && [...select.options].some((o) => o.value === saved && !o.disabled)) {
      select.value = saved;
      await selectExam(saved);
    }
  } catch (err) {
    select.innerHTML = "";
    select.append(new Option("Could not load the exams", ""));
    $("register-card").hidden = false;
    showMessage(err.message, false);
  }
}

async function selectExam(examId) {
  state.examId = examId || null;
  hideMessage();
  stopScanner();
  if (!state.examId) {
    $("register-card").hidden = $("list-card").hidden = $("exam-info").hidden = true;
    return;
  }
  localStorage.setItem("presence.exam", state.examId);
  $("register-card").hidden = $("list-card").hidden = $("exam-info").hidden = false;
  await loadAttendance();
  $("student").focus();
}

async function loadAttendance() {
  try {
    const data = await api(`exams/${state.examId}/attendance`);
    state.students = data.students;
    const pct = data.total ? Math.round((100 * data.registered) / data.total) : 0;
    $("progress-bar").style.width = `${pct}%`;
    $("progress-text").textContent =
      `${data.registered} of ${data.total} students registered · ${data.exam.course}, ${data.exam.date}`;
    renderStudents();
    showStudentName();
  } catch (err) {
    showMessage(err.message, false);
  }
}

// ---------------------------------------------------------------------------
// Student list
// ---------------------------------------------------------------------------

function renderStudents() {
  const list = $("students");
  const filter = $("filter").value;
  const query = $("search").value.trim().toLowerCase();
  const selected = $("student").value.trim();
  list.innerHTML = "";

  const shown = state.students.filter((s) => {
    if (filter === "done" && !s.sheet_id) return false;
    if (filter === "missing" && s.sheet_id) return false;
    return !query || String(s.student_id).includes(query) || (s.name || "").toLowerCase().includes(query);
  });

  for (const s of shown) {
    const li = document.createElement("li");
    li.classList.toggle("selected", String(s.student_id) === selected);

    const who = document.createElement("div");
    who.className = "who";
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = s.name || `Student ${s.student_id}`;
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `id ${s.student_id}` + (s.sheet_id ? ` · sheet ${s.sheet_id} · ${s.registered_at}` : "");
    who.append(name, meta);

    const badge = document.createElement("span");
    badge.className = `badge ${s.sheet_id ? "done" : "missing"}`;
    badge.textContent = s.sheet_id ? "Registered" : "Not registered";
    li.append(who, badge);

    if (s.sheet_id) {
      const undo = document.createElement("button");
      undo.type = "button";
      undo.className = "btn small danger";
      undo.textContent = "Undo";
      undo.addEventListener("click", (e) => { e.stopPropagation(); unregister(s); });
      li.append(undo);
    } else {
      li.addEventListener("click", () => {
        $("student").value = s.student_id;
        showStudentName();
        renderStudents();
        $("sheet").focus();
        $("register-card").scrollIntoView({ behavior: "smooth" });
      });
    }
    list.append(li);
  }
  if (!shown.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = state.students.length ? "No student matches." : "No students enrolled in this exam.";
    list.append(li);
  }
}

function showStudentName() {
  const id = $("student").value.trim();
  const s = state.students.find((x) => String(x.student_id) === id);
  const hint = $("student-name");
  if (!id) hint.textContent = "Or tap a student in the list below.";
  else if (!s) hint.textContent = "⚠ Not enrolled in this exam.";
  else if (s.sheet_id) hint.textContent = `${s.name || "Student"} already has sheet ${s.sheet_id}.`;
  else hint.textContent = s.name || "";
}

// ---------------------------------------------------------------------------
// Register / undo
// ---------------------------------------------------------------------------

async function register(event) {
  event.preventDefault();
  const button = $("register-btn");
  button.disabled = true;
  stopScanner();
  try {
    const result = await api(`exams/${state.examId}/attendance`, {
      method: "POST",
      body: JSON.stringify({ student_id: $("student").value.trim(), sheet_id: $("sheet").value.trim() }),
    });
    const s = state.students.find((x) => x.student_id === result.student_id);
    showMessage(`✓ ${s && s.name ? s.name : "Student " + result.student_id} registered with sheet ${result.sheet_id}.`, true);
    $("student").value = "";
    $("sheet").value = "";
    await loadAttendance();
    $("student").focus();
  } catch (err) {
    showMessage(err.message, false);
  } finally {
    button.disabled = false;
  }
}

async function unregister(student) {
  const who = student.name || `student ${student.student_id}`;
  if (!confirm(`Remove sheet ${student.sheet_id} from ${who}?`)) return;
  try {
    await api(`exams/${state.examId}/attendance/${student.student_id}`, { method: "DELETE" });
    showMessage(`Registration of ${who} removed.`, true);
    await loadAttendance();
  } catch (err) {
    showMessage(err.message, false);
  }
}

// ---------------------------------------------------------------------------
// QR code: live camera, or a photo (works on phones even without HTTPS)
// ---------------------------------------------------------------------------

function qrLibraryReady() {
  if (window.Html5Qrcode) return true;
  showMessage("The QR reader could not be loaded (no internet?). Type the sheet number instead.", false);
  return false;
}

function onQrRead(text) {
  $("sheet").value = text.trim();
  stopScanner();
  hideMessage();
  if (navigator.vibrate) navigator.vibrate(60);
  $("register-btn").focus();
}

async function startScanner() {
  if (state.scanner) return stopScanner();
  if (!qrLibraryReady()) return;
  if (!window.isSecureContext) {
    showMessage("The browser only opens the live camera on HTTPS pages. Use \"Take a photo\" or type the sheet number.", false);
    return;
  }
  $("reader").hidden = false;
  $("scan-btn").textContent = "Stop";
  state.scanner = new Html5Qrcode("reader");
  try {
    await state.scanner.start({ facingMode: "environment" }, { fps: 10, qrbox: 220 }, onQrRead, () => {});
  } catch (err) {
    showMessage(`Could not open the camera: ${err}. Use "Take a photo" or type the sheet number.`, false);
    stopScanner();
  }
}

function stopScanner() {
  const scanner = state.scanner;
  state.scanner = null;
  $("scan-btn").textContent = "Scan";
  $("reader").hidden = true;
  if (scanner) scanner.stop().catch(() => {}).finally(() => scanner.clear());
}

async function scanPhoto(event) {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || !qrLibraryReady()) return;
  const reader = new Html5Qrcode("qr-file-reader");
  try {
    onQrRead(await reader.scanFile(file, false));
  } catch {
    showMessage("No QR code found in the photo. Try again closer, or type the sheet number.", false);
  } finally {
    reader.clear();
  }
}

// ---------------------------------------------------------------------------

$("exam").addEventListener("change", (e) => selectExam(e.target.value));
$("register-form").addEventListener("submit", register);
$("student").addEventListener("input", () => { showStudentName(); renderStudents(); });
$("search").addEventListener("input", renderStudents);
$("filter").addEventListener("change", renderStudents);
$("scan-btn").addEventListener("click", startScanner);
$("photo").addEventListener("change", scanPhoto);
loadExams();

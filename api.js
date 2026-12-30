/* Connects the existing UI to the server. These definitions replace the localStorage versions. */
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const clean = v => typeof v === 'string' ? esc(v) : Array.isArray(v) ? v.map(clean)
  : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).map(([k, x]) => [esc(k), clean(x)])) : v;
const plain = s => String(s).replace(/&#(\d+);/g, (_, n) => String.fromCharCode(n));

async function api(path, data) {
  try {
    const res = await fetch('/api/' + path, data === undefined ? {} : { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'SubjectLearn' }, body: JSON.stringify(data) });
    const out = await res.json();
    if (!res.ok) { showToast(out.error); return false; }
    store = clean(out);   // all server text is escaped before the UI inserts it as HTML
    updateHeaderUserBadge();
    return true;
  } catch (e) { showToast('Cannot reach the server'); return false; }
}
const body = () => document.getElementById('ws-body');
saveStore = () => {}; logHistory = () => {};
try { localStorage.removeItem(STORAGE_KEY); } catch (e) {}
store = { users: [], currentUserId: null, questions: [], history: [] };
api('state');

/* The original account panel is kept; a small sign-in row is added because real accounts need a password. */
const originalAuth = renderAuthModule;
renderAuthModule = el => {
  originalAuth(el);
  if (getCurrentUser()) return;
  el.insertAdjacentHTML('beforeend', `<form onsubmit="handleLogin(event)" class="flex flex-wrap gap-2 mt-6 text-sm">
    <input name="email" type="email" required placeholder="Email" class="px-4 py-2 rounded-xl border border-black/15">
    <input name="password" type="password" required placeholder="Password" class="px-4 py-2 rounded-xl border border-black/15">
    <button class="px-5 py-2 rounded-full bg-black text-white text-xs">Sign in</button></form>`);
};
function switchDemoUser(id) {
  const form = body().querySelector('form[onsubmit^="handleLogin"]');
  if (!form) return showToast('Sign out first to switch accounts');
  form.email.value = plain(store.users.find(u => u.id === id).email);
  form.password.focus();
}
async function handleLogin(e) {
  e.preventDefault();
  if (await api('login', Object.fromEntries(new FormData(e.target)))) renderAuthModule(body());
}
async function handleRegister(e) {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target));
  if (await api('register', data)) {
    renderAuthModule(body());
    showToast(data.role === 'Student' ? 'Account created' : 'Created as Student. Teacher and Admin accounts are fixed for security.');
  }
}
async function logoutUser() { if (await api('logout', {})) renderAuthModule(body()); }
async function handlePostQuestion(e) {
  e.preventDefault();
  if (await api('questions', Object.fromEntries(new FormData(e.target)))) { showToast('Question published'); openModule(3); }
}
async function act(path, data, mode) { if (await api(path, data)) refreshCurrentModuleView(mode); }
function handleAddAnswer(e, questionId, mode) { e.preventDefault(); act('answers', { questionId, body: new FormData(e.target).get('answerBody') }, mode); }
function toggleQuestionLike(id, mode) { act('like', { target: id }, mode); }
function toggleAnswerLike(q, id, mode) { act('like', { target: id }, mode); }
function rateAnswer(q, answerId, stars, mode) { act('rate', { answerId, stars }, mode); }
function toggleAccepted(q, answerId, mode) { act('accept', { answerId }, mode); }

const originalAdmin = renderAdminModule;
renderAdminModule = el => {
  if (getCurrentUser()?.role !== 'Admin') { el.innerHTML = '<p>Sign in as an admin to open this page.</p>'; return; }
  originalAdmin(el);
};
/* Show the module at once, then redraw it with the latest server data. */
const originalOpen = openModule;
openModule = async id => {
  originalOpen(id);
  if (id !== 2 && id !== 1 && await api('state') && activeModuleId === id) originalOpen(id);
};
async function deleteQuestion(questionId) { if (await api('delete', { questionId })) renderAdminModule(body()); }
async function resetDemoData() { if (await api('reset', {})) renderAdminModule(body()); }
const originalToast = showToast;
showToast = m => originalToast(plain(m));


/* Keep the shared question feed fresh while a user is viewing it. */
setInterval(async () => {
  if (document.visibilityState !== 'visible' || activeModuleId !== 3) return;
  const viewedModule = activeModuleId;
  if (await api('state') && activeModuleId === viewedModule) originalOpen(viewedModule);
}, 20000);

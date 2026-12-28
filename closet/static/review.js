const picker = document.querySelector('#batch');
const uploads = document.querySelector('#uploads');
const drafts = document.querySelector('#drafts');
const auto = document.querySelector('#auto');
// ponytail: a promise chain serializes requests to the single desktop worker.
let analysisQueue = Promise.resolve();

async function post(url, body) {
  const response = await fetch(url, { method: 'POST', body });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(typeof result.detail === 'string' ? result.detail : 'Request failed.');
  }
  return result;
}

async function analyze(card, edited) {
  const form = card.querySelector('form');
  const button = form.querySelector('.analyze');
  const status = form.querySelector('[role="status"]');
  status.textContent = 'Reading photo…';
  try {
    const result = await post('/review/' + card.dataset.id + '/analyze');
    for (const [name, value] of Object.entries(result)) {
      const field = form.elements.namedItem(name);
      if (!field || edited.has(field) || field.value) continue;
      field.value = value;
      field.classList.add('suggested');
    }
    status.textContent = 'Check the details before approving.';
  } catch {
    status.textContent = 'Analysis unavailable. Enter details manually or retry.';
  } finally {
    button.disabled = false;
  }
}

function setup(card, automatic) {
  const edited = new Set();
  const form = card.querySelector('form');
  const quantity = card.querySelector('[name="quantity"]');
  let saving = Promise.resolve();
  quantity.addEventListener('input', () => {
    if (!quantity.validity.valid) return;
    const body = new URLSearchParams({quantity: quantity.value});
    saving = saving.then(() => post('/review/' + card.dataset.id + '/quantity', body))
      .catch(() => {
        form.querySelector('[role="status"]').textContent = 'Quantity could not be saved. Retry or approve to save it.';
      });
  });
  const button = form.querySelector('.analyze');
  form.addEventListener('input', event => {
    edited.add(event.target);
    event.target.classList.remove('suggested');
  });
  function enqueue() {
    button.disabled = true;
    form.querySelector('[role="status"]').textContent = 'Waiting for analysis…';
    analysisQueue = analysisQueue.then(() => analyze(card, edited));
  }
  button.addEventListener('click', enqueue);
  if (automatic) enqueue();
}

for (const card of drafts.querySelectorAll('article')) setup(card, false);

async function refresh(ids, automatic) {
  const response = await fetch('/review');
  if (!response.ok) throw new Error('Reload Review to see uploaded photos.');
  const page = new DOMParser().parseFromString(await response.text(), 'text/html');
  document.querySelector('nav a[href="/review"]').textContent =
    page.querySelector('nav a[href="/review"]').textContent;
  for (const card of page.querySelectorAll('#drafts article')) {
    if (drafts.querySelector('[data-id="' + card.dataset.id + '"]')) continue;
    document.querySelector('#empty-review')?.remove();
    drafts.append(card);
    setup(card, automatic && ids.has(card.dataset.id));
  }
}

function uploadJob(file) {
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  const row = document.createElement('p');
  uploads.append(row);
  row.textContent = file.name + ' · Waiting';
  async function upload() {
    row.textContent = file.name + ' · Generating catalog photo…';
    const body = new FormData();
    body.append('key', key);
    body.append('photo', file);
    try {
      const result = await post('/review', body);
      row.textContent = file.name + ' · Ready for review';
      return result.id;
    } catch (error) {
      row.textContent = file.name + ' · ' + error.message + ' ';
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.textContent = 'Retry';
      retry.addEventListener('click', () => send([upload]));
      row.append(retry);
    }
  }
  return upload;
}

async function send(jobs) {
  const automatic = auto.checked;
  const ids = new Set();
  picker.disabled = true;
  try {
    for (const upload of jobs) {
      const id = await upload();
      if (id) ids.add(id);
    }
    if (ids.size) await refresh(ids, automatic);
  } catch {
    uploads.append('Reload Review to see uploaded photos.');
  } finally {
    picker.disabled = false;
  }
}

picker.addEventListener('change', () => {
  const jobs = Array.from(picker.files, uploadJob);
  picker.value = '';
  send(jobs);
});

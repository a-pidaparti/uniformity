const picker = document.querySelector('#batch');
const uploads = document.querySelector('#uploads');
const drafts = document.querySelector('#drafts');
const auto = document.querySelector('#auto');
const reviewLink = document.querySelector('nav a[href="/review"]');

function updateCount() {
  const count = drafts.querySelectorAll('article').length;
  reviewLink.textContent = count ? 'Review (' + count + ')' : 'Review';
  document.querySelector('#empty-review').hidden = count > 0;
}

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

function setup(card) {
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
  button.addEventListener('click', () => {
    button.disabled = true;
    analyze(card, edited);
  });

  // Keep other drafts and in-flight uploads on the page during approval.
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const url = event.submitter?.getAttribute('formaction') || form.action;
    const actions = form.querySelectorAll('button[type="submit"]');
    for (const action of actions) action.disabled = true;
    try {
      const response = await fetch(url, { method: 'POST', body: new FormData(form), redirect: 'manual' });
      if (response.type !== 'opaqueredirect' && !response.ok) throw new Error();
      card.remove();
      updateCount();
    } catch {
      form.querySelector('[role="status"]').textContent = 'Could not save. Check the fields and retry.';
      for (const action of actions) action.disabled = false;
    }
  });
}

for (const card of drafts.querySelectorAll('article')) setup(card);

function uploadJob(file) {
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  const automatic = auto.checked;
  const row = document.createElement('p');
  uploads.append(row);
  row.textContent = file.name + ' · Waiting';
  async function upload(retrying = false) {
    row.textContent = file.name + ' · Generating catalog photo…';
    try {
      let result;
      if (retrying) result = await post('/review', new URLSearchParams({key}));
      if (!result || result.missing) {
        const body = new FormData();
        body.append('key', key);
        body.append('automatic', automatic);
        body.append('photo', file);
        result = await post('/review', body);
      }
      if (result.card && !drafts.querySelector('[data-id="' + key + '"]')) {
        drafts.insertAdjacentHTML('beforeend', result.card);
        setup(drafts.lastElementChild);
        updateCount();
      }
      row.remove();
    } catch (error) {
      row.textContent = file.name + ' · ' + error.message + ' ';
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.textContent = 'Retry';
      retry.addEventListener('click', () => {
        retry.disabled = true;
        send(() => upload(true));
      });
      row.append(retry);
    }
  }
  return upload;
}

// ponytail: serialize generation for the one signed-in desktop worker.
let queue = Promise.resolve();
function send(upload) {
  queue = queue.then(upload);
}

picker.addEventListener('change', () => {
  for (const file of picker.files) send(uploadJob(file));
  picker.value = '';
});

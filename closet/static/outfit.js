const suggest = document.querySelector('#suggest-outfit');
const form = suggest.form;
const status = document.querySelector('#outfit-status');
let revision = 0;
const weather = document.querySelector('#use-weather');
const locationInput = document.querySelector('#location');
const forecast = document.querySelector('#forecast');
const summary = document.querySelector('#weather-status');
let token = '';
let lookup = 0;

function resetWeather() {
  lookup++;
  token = '';
  summary.textContent = '';
  forecast.disabled = false;
  document.querySelector('#weather-controls').hidden = !weather.checked;
  suggest.disabled = weather.checked;
}

weather.addEventListener('change', resetWeather);
locationInput.addEventListener('input', resetWeather);
forecast.addEventListener('click', async () => {
  resetWeather();
  revision++;
  const request = lookup;
  const location = locationInput.value.trim();
  if (location.length < 2) {
    summary.textContent = 'Enter a city first.';
    return;
  }
  forecast.disabled = true;
  summary.textContent = 'Checking today’s forecast…';
  try {
    const response = await fetch('/outfits/forecast', {
      method: 'POST', body: new URLSearchParams({location})
    });
    const result = await response.json();
    if (request !== lookup) return;
    if (!response.ok) throw new Error(result.detail);
    token = result.token;
    summary.textContent = result.location + ' · ' + result.date + ' · ' + result.conditions;
    suggest.disabled = false;
  } catch {
    if (request === lookup) summary.textContent = 'Could not find today’s forecast. Check the location or turn off weather.';
  } finally {
    if (request === lookup) forecast.disabled = false;
  }
});

function preview() {
  const picks = form.querySelectorAll('.pick input:checked');
  document.querySelector('#preview').replaceChildren(
    ...Array.from(picks, input => {
      const garment = input.parentElement.cloneNode(true);
      garment.querySelector('input').remove();
      return garment;
    })
  );
}

form.addEventListener('submit', event => event.preventDefault());
document.querySelector('#reset-outfit').addEventListener('click', () => {
  form.reset();
  resetWeather();
  form.dispatchEvent(new Event('input'));
});
preview();
form.addEventListener('input', () => {
  preview();
  revision += 1;
  status.textContent = '';
});

suggest.addEventListener('click', async () => {
  const requested = revision;
  suggest.disabled = true;
  status.textContent = 'Asking Codex for an outfit…';
  try {
    const body = new FormData(form);
    if (weather.checked) body.set('forecast_token', token);
    const response = await fetch('/outfits/suggest', { method: 'POST', body });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Outfit suggestion unavailable.');
    if (revision !== requested) return;
    for (const radio of form.querySelectorAll('input[type="radio"]')) {
      radio.checked = radio.value === (result[radio.name] ?? '');
    }
    preview();
    status.textContent = result.why;
  } catch (error) {
    if (revision === requested) status.textContent = error.message;
  } finally {
    suggest.disabled = weather.checked && !token;
  }
});

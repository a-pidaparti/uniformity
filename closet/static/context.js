for (const group of document.querySelectorAll('[data-context]')) {
  const status = group.querySelector('[role=status]');
  for (const button of group.querySelectorAll('button')) {
    button.addEventListener('click', async () => {
      button.disabled = true;
      status.textContent = '';
      try {
        const response = await fetch(group.dataset.context, {
          method: 'POST',
          body: new URLSearchParams({context: button.value})
        });
        if (!response.ok) throw new Error();
        button.setAttribute('aria-pressed', (await response.json()).selected);
      } catch {
        status.textContent = 'Refresh to check your tags.';
      } finally {
        button.disabled = false;
      }
    });
  }
}

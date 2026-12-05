(() => {
  const dialog = document.querySelector('#cart');
  const list = dialog.querySelector('#cart-items');
  const storageKey = 'amante-da-picanha.cart.v1';
  const currency = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
  const quantities = new Map();
  const products = new Map();

  for (const button of document.querySelectorAll('#catalog [data-product]')) {
    const card = button.closest('.card');
    products.set(button.dataset.product, {
      name: card.querySelector('h3').textContent,
      detail: card.querySelector('small').textContent,
      cents: Number(card.querySelector('.product-action strong').textContent.replace(/\D/g, ''))
    });
  }

  try {
    const saved = JSON.parse(localStorage.getItem(storageKey)) || {};
    for (const [id, count] of Object.entries(saved)) {
      if (products.has(id) && Number.isSafeInteger(count) && count > 0) quantities.set(id, count);
    }
  } catch { /* The cart still works in memory when storage is unavailable. */ }

  function render() {
    list.replaceChildren();
    let units = 0;
    let subtotal = 0;
    for (const [id, count] of quantities) {
      const product = products.get(id);
      const row = dialog.querySelector('#cart-row').content.firstElementChild.cloneNode(true);
      row.dataset.product = id;
      row.querySelector('.cart-name').textContent = product.name;
      row.querySelector('.cart-detail').textContent = product.detail + ' · ' + currency.format(product.cents / 100) + ' por unidade';
      row.querySelector('.cart-controls span').textContent = count;
      const labels = ['Diminuir quantidade', 'Aumentar quantidade', 'Remover'];
      row.querySelectorAll('button').forEach((button, index) => {
        button.setAttribute('aria-label', labels[index] + ' — ' + product.name + ', ' + product.detail);
      });
      list.append(row);
      units += count;
      subtotal += product.cents * count;
    }
    document.querySelector('#cart-count').textContent = units;
    document.querySelector('#cart-open').setAttribute('aria-label', 'Abrir carrinho, ' + units + (units === 1 ? ' item' : ' itens'));
    dialog.querySelector('#cart-empty').hidden = quantities.size > 0;
    dialog.querySelector('#cart-total').textContent = currency.format(subtotal / 100);
  }

  function setQuantity(id, count) {
    if (count > 0) quantities.set(id, count);
    else quantities.delete(id);
    try {
      localStorage.setItem(storageKey, JSON.stringify(Object.fromEntries(quantities)));
    } catch { /* Keep the in-memory selection. */ }
    render();
  }

  document.querySelector('#catalog').addEventListener('click', event => {
    const button = event.target.closest('button[data-product]');
    if (!button || event.defaultPrevented) return;
    const id = button.dataset.product;
    setQuantity(id, (quantities.get(id) || 0) + 1);
  });
  document.querySelector('#cart-open').addEventListener('click', () => dialog.showModal());
  list.addEventListener('click', event => {
    const button = event.target.closest('button[data-change]');
    if (!button) return;
    const row = button.closest('li');
    const index = Array.from(list.children).indexOf(row);
    const id = row.dataset.product;
    const change = button.dataset.change;
    setQuantity(id, change === 'remove' ? 0 : quantities.get(id) + Number(change));
    const nextRow = list.children[index] || list.lastElementChild;
    const focusTarget = nextRow?.querySelector('[data-change="' + change + '"]') || dialog.querySelector('form button');
    focusTarget.focus();
  });
  render();
})();

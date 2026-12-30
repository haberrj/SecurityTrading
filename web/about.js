const response = await fetch('/api/v1/me');
if (response.ok) {
  const { legal, disclosures } = await response.json();
  document.querySelector('#legal').textContent = legal;
  document.querySelector('#disclosures').textContent = disclosures;
}

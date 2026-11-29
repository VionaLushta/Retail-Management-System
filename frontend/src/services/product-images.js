import descriptions from './product-image-descriptions.json';

const normalize = value => String(value ?? '').trim().replace(/\s+/g, ' ').toUpperCase();
function illustratedName(product) {
  const code = String(product?.stock_code ?? '').replace(/^84031a$/, '84031A');
  const description = normalize(product?.description);
  if (!Object.hasOwn(descriptions, code) || !description) return null;
  const [illustratedDescription] = descriptions[code];
  if (!descriptions[code].some(value => normalize(value) === description)) return null;
  return illustratedDescription;
}

export function productName(product) {
  return illustratedName(product) || product.description || product.stock_code;
}

export function imageFor(product) {
  const illustratedDescription = illustratedName(product);
  if (!illustratedDescription) return null;
  const code = String(product.stock_code).replace(/^84031a$/, '84031A');
  return { src: `/images/products/${code}.png`, alt: `AI-generated illustration of ${illustratedDescription}. Not a verified original product photograph.` };
}
export const provenance = {
  origin: 'Not provided by the dataset',
  source: 'Online Retail · UCI Machine Learning Repository',
  countryNote: 'Country in the source records describes the transaction/customer location, not where the product was made.',
};

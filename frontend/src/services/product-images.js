// Local, AI-generated interpretations. Matching requires both source stock code
// and description; never assign an image by database ID or invent a source photo.
const descriptions = {
  '85123A': 'WHITE HANGING HEART T-LIGHT HOLDER',
  '71053': 'WHITE METAL LANTERN',
  '84406B': 'CREAM CUPID HEARTS COAT HANGER',
  '84029G': 'KNITTED UNION FLAG HOT WATER BOTTLE',
  '84029E': 'RED WOOLLY HOTTIE WHITE HEART.',
  '22752': 'SET 7 BABUSHKA NESTING BOXES',
  '21730': 'GLASS STAR FROSTED T-LIGHT HOLDER',
  '22633': 'HAND WARMER UNION JACK',
};
const normalize = value => String(value ?? '').trim().replace(/\s+/g, ' ').toUpperCase();
export function imageFor(product) {
  const code = String(product?.stock_code ?? '');
  if (!descriptions[code] || normalize(product.description) !== normalize(descriptions[code])) return null;
  return { src: `/images/products/${code}.png`, alt: `AI-generated illustration of ${product.description}. Not a verified original product photograph.` };
}
export const provenance = {
  origin: 'Not provided by the dataset',
  source: 'Online Retail · UCI Machine Learning Repository',
  countryNote: 'Country in the source records describes the transaction/customer location, not where the product was made.',
};

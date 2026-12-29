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

const photos = {
  '85123A': {
    description: 'WHITE HANGING HEART T-LIGHT HOLDER',
    src: 'https://1.bonami.cz/images/fit-crop-fill/cb/cd/cbcdd10d33ab8df6762202495f04634061af6c12-600x600.jpeg',
  },
  '71053': {
    description: 'WHITE METAL LANTERN',
    src: 'https://www.ikea.com/cz/en/images/products/borrby-lantern-for-block-candle-in-outdoor-white__0902758_pe586327_s5.jpg',
  },
  '84029G': {
    description: 'KNITTED UNION FLAG HOT WATER BOTTLE',
    src: 'https://cloud.cazaar.co.uk/887b4cac-ba92-4833-bf9b-c5246badf445.jpg',
  },
  '84406B': {
    description: "CREAM CUPID HEARTS COAT HANGER",
    src: 'https://assets.wfcdn.com/im/52007871/compr-r85/2151/215192399/Scroll%2BHeart%2BCoat%2BHook.jpg',
  },
  '84029E': {
    description: "RED WOOLLY HOTTIE WHITE HEART.",
    src: 'https://www.nearlynewcashmere.co.uk/cdn/shop/files/8DA1EFC4-ACBB-4E8C-8582-74BF1BDB3112.jpg?v=1703090893&width=720',
  },
  '22752': {
    description: "SET 7 BABUSHKA NESTING BOXES",
    src: 'https://www.indigobluetrading.com/cdn/shop/products/russian-doll-nesting-boxes-stacked.jpeg?v=1407355105',
  },
  '21730': {
    description: "GLASS STAR FROSTED T-LIGHT HOLDER",
    src: 'https://cdn.shopify.com/s/files/1/0447/0957/6866/products/30131242.jpg?v=1694481107',
  },
  '22633': {
    description: "HAND WARMER UNION JACK",
    src: 'https://wheatybags.co.uk/sites/default/files/styles/google/public/Wheat-Bag-Bottle-Shaped-Microwaveable-Heating-Pad-with-Printed-Design-24cm-Red-White-and-Blue-Classic-Fabric.jpg.webp',
  },
  '22632': {
    description: "HAND WARMER RED POLKA DOT",
    src: 'https://images.nexusapp.co/assets/63/82/50/9347959.jpg',
  },
  '84879': {
    description: "ASSORTED COLOUR BIRD ORNAMENT",
    src: 'https://img.christmasmouse.com/images/104369.jpg',
  },
  '22745': {
    description: "POPPY'S PLAYHOUSE BEDROOM",
    src: 'https://mentari.toys/cdn/shop/products/bedroom-mt7625-361492.jpg?v=1702456066',
  },
  '22748': {
    description: "POPPY'S PLAYHOUSE KITCHEN",
    src: 'https://www.gompels.co.uk/image/cache/data/85948-olly-and-oby-dolls-house-furniture-kitchen-1500x1500.webp',
  },
};

const localDemoPhotos = {
  '22310': {
    description: 'IVORY KNITTED MUG COSY',
    src: 'https://i.ebayimg.com/images/g/5awAAOSwj6lbwJEI/s-l400.jpg',
  },
  '22623': {
    description: 'BOX OF VINTAGE JIGSAW BLOCKS',
    src: 'https://www.indigobluetrading.com/cdn/shop/products/box-of-vintage-jigsaw-blocks.jpeg?v=1407358889',
  },
  '22727': {
    description: 'ALARM CLOCK BAKELIKE RED',
    src: 'https://www.indigobluetrading.com/cdn/shop/products/red-retro-alarm-clock-22727_1024x1024.jpg?v=1462286062',
  },
  '22726': {
    description: 'ALARM CLOCK BAKELIKE GREEN',
    src: 'https://www.rexlondon.com/sites/default/files/styles/square_800px/public/2025-03/22726_1-retro-alarm-clock-green.png?_buster=-Ls16pKw&itok=4Gpk0MGn',
  },
  '22629': {
    description: 'SPACEBOY LUNCH BOX',
    src: 'https://www.rexlondon.com/sites/default/files/spaceboy-lunch-box-22629.jpg?_buster=MMQYz88g',
  },
  '21731': {
    description: 'RED TOADSTOOL LED NIGHT LIGHT',
    src: 'https://www.glow.co.uk/media/catalog/product/cache/1/image/960x/0f396e8a55728e79b48334e699243c07/t/o/toadstool-night-light-3.jpg',
  },
  '21871': {
    description: 'SAVE THE PLANET MUG',
    src: 'https://www.rexlondon.com/sites/default/files/21871_0.jpg?_buster=c79oJH6i',
  },
  '21068': {
    description: 'VINTAGE BILLBOARD LOVE/HATE MUG',
    src: 'https://www.rexlondon.com/sites/default/files/styles/square_800px/public/billboard-font-lovehate-mug-21068.jpg?_buster=layy2UmP&itok=QPL2ELQz',
  },
};

export function productName(product) {
  return illustratedName(product) || product.description || product.stock_code;
}

export function imageFor(product, { localDemo = false } = {}) {
  const code = String(product?.stock_code ?? '');
  const photo = Object.hasOwn(photos, code) ? photos[code]
    : localDemo && Object.hasOwn(localDemoPhotos, code) ? localDemoPhotos[code] : null;
  if (photo && normalize(product?.description) === photo.description) {
    return { src: photo.src, alt: `Reference photo for ${product.description}`, kind: 'reference' };
  }
  if (localDemo) return null;
  const description = illustratedName(product);
  if (!description) return null;
  const normalizedCode = code.replace(/^84031a$/, '84031A');
  return { src: `/images/products/${normalizedCode}.png`,
    alt: `AI-generated illustration of ${description}. Not a verified original product photograph.`, kind: 'illustration' };
}

export const provenance = {
  origin: 'Not provided by the dataset',
  source: 'Online Retail · UCI Machine Learning Repository',
  countryNote: 'Country in the source records describes the transaction/customer location, not where the product was made.',
};

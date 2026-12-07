const profiles = import.meta.glob('../../../assets/facas/models/*.json', { eager: true, import: 'default' })
const images = import.meta.glob(['../../../assets/facas/models/*.webp', '!../../../assets/facas/models/*-badge.webp'], { eager: true, query: '?url', import: 'default' })
const badges = import.meta.glob('../../../assets/facas/svg/*.svg', { eager: true, query: '?url', import: 'default' })
// Reference pixel bounds isolate lettering and badges from the blade edge and grip.
const cutoutBoxes = {
  cruzeiro: [945, 380, 1585, 578],
  corinthians: [1000, 333, 1640, 545],
  palmeiras: [560, 336, 1123, 522],
  'sao-paulo': [1002, 357, 1740, 541],
  botafogo: [465, 363, 1113, 540],
  flamengo: [603, 379, 1130, 516],
  vitoria: [495, 492, 1055, 704],
}

export const KNIFE_TEAMS = ['cruzeiro', 'corinthians', 'palmeiras', 'sao-paulo', 'botafogo', 'flamengo', 'vitoria'].map(id => ({
  ...profiles[`../../../assets/facas/models/${id}.json`],
  id,
  cutoutBox: cutoutBoxes[id],
  finishSrc: images[`../../../assets/facas/models/${id}.webp`],
  badgeSrc: badges[`../../../assets/facas/svg/${id}-logo-footylogos.svg`],
}))

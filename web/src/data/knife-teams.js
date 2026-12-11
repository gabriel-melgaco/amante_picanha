const profiles = import.meta.glob('../../../assets/facas/models/*.json', { eager: true, import: 'default' })
const images = import.meta.glob(['../../../assets/facas/models/*.webp', '!../../../assets/facas/models/*-badge.webp'], { eager: true, query: '?url', import: 'default' })
const badges = import.meta.glob('../../../assets/facas/svg/*.svg', { eager: true, query: '?url', import: 'default' })
const cupImages = import.meta.glob(['../../../assets/copos/copo_*.jpeg', '!../../../assets/copos/copo_térmico_modelo.jpeg'], { eager: true, query: '?url', import: 'default' })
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
// Bounds of the flat 360° artwork in each cup reference image.
const cupArt = {
  cruzeiro: ['copo_cruzeiro.jpeg', [535, 164, 1618, 562], 0x16468b],
  corinthians: ['copo_corinthians.jpeg', [545, 154, 1599, 586], 0x17191b],
  palmeiras: ['copo_palmeiras.jpeg', [579, 154, 1531, 596], 0x3c572d],
  'sao-paulo': ['copo_sao_paulo.jpeg', [458, 159, 1772, 559], 0x17191b],
  botafogo: ['copo_botafogo.jpeg', [534, 141, 1618, 577], 0x17191b],
  flamengo: ['copo_flamengo.jpeg', [337, 150, 2014, 569], 0x17191b],
  vitoria: ['copo_vitoria.jpeg', [503, 175, 1682, 543], 0x17191b],
}

export const KNIFE_TEAMS = ['cruzeiro', 'corinthians', 'palmeiras', 'sao-paulo', 'botafogo', 'flamengo', 'vitoria'].map(id => ({
  ...profiles[`../../../assets/facas/models/${id}.json`],
  id,
  cutoutBox: cutoutBoxes[id],
  finishSrc: images[`../../../assets/facas/models/${id}.webp`],
  badgeSrc: badges[`../../../assets/facas/svg/${id}-logo-footylogos.svg`],
  cupSrc: cupImages[`../../../assets/copos/${cupArt[id][0]}`],
  cupCrop: cupArt[id][1],
  cupBodyColor: cupArt[id][2],
}))

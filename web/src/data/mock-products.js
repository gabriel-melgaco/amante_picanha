import heineken9 from '../../../assets/heineken-9.png'
import heineken10 from '../../../assets/heineken-10.png'
import caboDeOsso from '../../../assets/cabo-de-osso.png'
import desossadeira from '../../../assets/desossadeira.png'
import facaCruzeiro from '../../../assets/faca-cruzeiro.webp'
import tabuaBoi from '../../../assets/tabua-boi.webp'
import picanheira from '../../../assets/picanheira.webp'
import azedinha from '../../../assets/azedinha.webp'
import picanheiraRoxa from '../../../assets/picanheira-roxa.webp'
import avental from '../../../assets/avental.webp'
import garra from '../../../assets/garra.webp'
import grelha from '../../../assets/grelha.webp'
import bonePreto from '../../../assets/bone-preto.webp'

/** @typedef {{id:number, slug:string, name:string, detail:string, price:string, image:string, category:string}} Product */

/** @type {Product[]} */
export const PRODUCTS = [
  { id: 1, slug: 'faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur', name: 'Heineken com abridor', detail: '9″ · Com estojo', price: '329.00', image: heineken9, category: 'facas' },
  { id: 2, slug: 'faca-10-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur', name: 'Heineken com abridor', detail: '10″ · Com estojo', price: '399.00', image: heineken10, category: 'facas' },
  { id: 3, slug: 'faca-de-cabo-de-osso-8-p-6x-s-j-7', name: 'Faca de cabo de osso', detail: '8″ · Cabo de osso', price: '189.00', image: caboDeOsso, category: 'facas' },
  { id: 4, slug: 'faca-desossadeira-pix-ou-6-x-sem-juros', name: 'Faca desossadeira', detail: 'Preparo de carnes', price: '159.00', image: desossadeira, category: 'facas' },
  { id: 5, slug: 'faca-time-cruzeiro-10-pol-cabo-de-resina-6x-s-j-2', name: 'Faca Cruzeiro', detail: '10″ · Cabo de resina', price: '249.00', image: facaCruzeiro, category: 'facas' },
  { id: 6, slug: 't%C3%A1bua-boi', name: 'Tábua Boi', detail: 'Corte e serviço', price: '249.00', image: tabuaBoi, category: 'tabuas' },
  { id: 7, slug: 't%C3%A1bua-de-corte-picanheira', name: 'Tábua Picanheira', detail: 'Corte e serviço', price: '219.00', image: picanheira, category: 'tabuas' },
  { id: 8, slug: 't%C3%A1bua-de-corte-praia-azedinha', name: 'Tábua Praia Azedinha', detail: 'Corte e serviço', price: '179.00', image: azedinha, category: 'tabuas' },
  { id: 9, slug: 't-abua-picanheira-roxa', name: 'Tábua Picanheira Roxa', detail: 'Corte e serviço', price: '199.00', image: picanheiraRoxa, category: 'tabuas' },
  { id: 10, slug: 'avental-couro-ecol%C3%B3gico-preto-baixo-relevo', name: 'Avental preto', detail: 'Couro ecológico', price: '149.00', image: avental, category: 'diversos' },
  { id: 11, slug: 'kit-garra-de-urso-prata-com-base', name: 'Garra de urso prata', detail: 'Com base', price: '119.00', image: garra, category: 'diversos' },
  { id: 12, slug: 'grelha-argentina', name: 'Grelha argentina', detail: 'Para churrasqueira', price: '199.00', image: grelha, category: 'diversos' },
  { id: 13, slug: 'bon%C3%A9-amante-da-picanha-preto', name: 'Boné Amante da Picanha', detail: 'Preto', price: '59.00', image: bonePreto, category: 'diversos' },
]

export function mockProductsPage() {
  return { count: PRODUCTS.length, next: null, previous: null, results: PRODUCTS }
}

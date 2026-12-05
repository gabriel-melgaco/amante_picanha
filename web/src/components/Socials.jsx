import instagram from '../../../assets/instagram.png'
import facebook from '../../../assets/facebook.png'
import whatsapp from '../../../assets/whatsapp.png'

export default function Socials() {
  return (
    <div className="socials" role="group" aria-label="Redes sociais da Amante da Picanha">
      <a href="https://www.instagram.com/amante_da_picanha/"><img src={instagram} alt="Instagram" /></a>
      <a href="https://www.facebook.com/amantedapicanha20"><img src={facebook} alt="Facebook" /></a>
      <a href="https://api.whatsapp.com/send?phone=5522981866809"><img src={whatsapp} alt="WhatsApp" /></a>
    </div>
  )
}

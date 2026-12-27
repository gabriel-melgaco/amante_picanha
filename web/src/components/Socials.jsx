import instagram from '../../../assets/instagram.png'
import facebook from '../../../assets/facebook.png'
import whatsapp from '../../../assets/whatsapp.png'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

export default function Socials({ content = DEFAULT_HOME_CONTENT }) {
  return (
    <div className="socials" role="group" aria-label="Redes sociais da Amante da Picanha">
      <a href={content.social_instagram_url}><img src={instagram} alt="Instagram" /></a>
      <a href={content.social_facebook_url}><img src={facebook} alt="Facebook" /></a>
      <a href={content.social_whatsapp_url}><img src={whatsapp} alt="WhatsApp" /></a>
    </div>
  )
}

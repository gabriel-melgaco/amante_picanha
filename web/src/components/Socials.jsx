import instagram from '../../../assets/instagram.png'
import facebook from '../../../assets/facebook.png'
import whatsapp from '../../../assets/whatsapp.png'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import EditableText from './EditableText.jsx'

export default function Socials({ content = DEFAULT_HOME_CONTENT }) {
  return (
    <div className="socials" role="group" aria-label="Redes sociais da Amante da Picanha">
      <EditableText
        as="a"
        field="social_instagram_url"
        href={content.social_instagram_url}
      >
        <img src={instagram} alt="Instagram" />
      </EditableText>
      <EditableText
        as="a"
        field="social_facebook_url"
        href={content.social_facebook_url}
      >
        <img src={facebook} alt="Facebook" />
      </EditableText>
      <EditableText
        as="a"
        field="social_whatsapp_url"
        href={content.social_whatsapp_url}
      >
        <img src={whatsapp} alt="WhatsApp" />
      </EditableText>
    </div>
  )
}

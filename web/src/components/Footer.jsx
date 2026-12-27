import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

export default function Footer({ content = DEFAULT_HOME_CONTENT }) {
  return (
    <footer>
      <p><strong>{content.footer_brand}</strong> · {content.footer_document}</p>
      <p>{content.footer_about_prefix} <a href={content.footer_about_url}>{content.footer_about_link_label}</a>{content.footer_about_suffix}</p>
      <p>{content.footer_contact_prefix} <a href={content.footer_whatsapp_url}>{content.footer_whatsapp_label}</a> {content.footer_contact_email_prefix} <a href={`mailto:${content.footer_email}`}>{content.footer_email}</a>.</p>
    </footer>
  )
}

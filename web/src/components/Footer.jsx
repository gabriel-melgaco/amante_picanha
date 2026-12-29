import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import EditableText from './EditableText.jsx'

export default function Footer({ content = DEFAULT_HOME_CONTENT }) {
  return (
    <footer>
      <p>
        <strong>
          <EditableText field="footer_brand" value={content.footer_brand} />
        </strong>
        {' · '}
        <EditableText field="footer_document" value={content.footer_document} />
      </p>
      <p>
        <EditableText
          field="footer_about_prefix"
          value={content.footer_about_prefix}
        />
        {' '}
        <EditableText
          as="a"
          field="footer_about_link_label"
          related={['footer_about_url']}
          href={content.footer_about_url}
          value={content.footer_about_link_label}
        />
        <EditableText
          field="footer_about_suffix"
          value={content.footer_about_suffix}
        />
      </p>
      <p>
        <EditableText
          field="footer_contact_prefix"
          value={content.footer_contact_prefix}
        />
        {' '}
        <EditableText
          as="a"
          field="footer_whatsapp_label"
          related={['footer_whatsapp_url']}
          href={content.footer_whatsapp_url}
          value={content.footer_whatsapp_label}
        />
        {' '}
        <EditableText
          field="footer_contact_email_prefix"
          value={content.footer_contact_email_prefix}
        />
        {' '}
        <EditableText
          as="a"
          field="footer_email"
          href={`mailto:${content.footer_email}`}
          value={content.footer_email}
        />
        .
      </p>
    </footer>
  )
}

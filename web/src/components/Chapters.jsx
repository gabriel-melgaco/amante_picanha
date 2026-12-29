import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import EditableText from './EditableText.jsx'

export default function Chapters({ content = DEFAULT_HOME_CONTENT }) {
  return (
    <>
      <section className="chap B" data-c="0">
        <EditableText
          as="div"
          className="eyebrow"
          field="hero_eyebrow"
          value={content.hero_eyebrow}
        />
        <h1>
          <EditableText
            field="hero_title_line1"
            value={content.hero_title_line1}
          />
          <br />
          <EditableText
            field="hero_title_line2"
            value={content.hero_title_line2}
          />
        </h1>
      </section>
      <section className="chap mid L" data-c="0.1667">
        <EditableText
          as="div"
          className="eyebrow"
          field="cut_eyebrow"
          value={content.cut_eyebrow}
        />
        <h2><EditableText field="cut_title" value={content.cut_title} /></h2>
        <p className="d">
          <EditableText field="cut_body" value={content.cut_body} />
        </p>
      </section>
      <section className="chap mid L cup-chapter" data-c="0.3333" data-cup="true" aria-hidden="true">
        <EditableText
          as="div"
          className="eyebrow"
          field="cup_identity_eyebrow"
          value={content.cup_identity_eyebrow}
        />
        <h2>
          <EditableText
            field="cup_identity_title"
            value={content.cup_identity_title}
          />
        </h2>
        <p className="d">
          <EditableText
            field="cup_identity_body"
            value={content.cup_identity_body}
          />
        </p>
      </section>
      <section className="chap mid R" data-c="0.5">
        <EditableText
          as="div"
          className="eyebrow"
          field="profile_eyebrow"
          value={content.profile_eyebrow}
        />
        <h2>
          <EditableText field="profile_title" value={content.profile_title} />
        </h2>
        <p className="d">
          <EditableText field="profile_body" value={content.profile_body} />
        </p>
      </section>
      <section className="chap mid L cup-chapter" data-c="0.6667" data-cup="true" aria-hidden="true">
        <EditableText
          as="div"
          className="eyebrow"
          field="cup_set_eyebrow"
          value={content.cup_set_eyebrow}
        />
        <h2>
          <EditableText field="cup_set_title" value={content.cup_set_title} />
        </h2>
        <p className="d">
          <EditableText field="cup_set_body" value={content.cup_set_body} />
        </p>
      </section>
      <section className="chap mid L" data-c="0.8333">
        <EditableText
          as="div"
          className="eyebrow"
          field="grip_eyebrow"
          value={content.grip_eyebrow}
        />
        <h2><EditableText field="grip_title" value={content.grip_title} /></h2>
        <p className="d">
          <EditableText field="grip_body" value={content.grip_body} />
        </p>
      </section>
      <div id="cut-glint" aria-hidden="true"></div>

      <div id="z">Z 0.00</div>
      <button className="scroll-cue" type="button" hidden>
        <EditableText field="scroll_cue" value={content.scroll_cue} />
        <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3v16m-6-6 6 6 6-6" /></svg>
      </button>
    </>
  )
}

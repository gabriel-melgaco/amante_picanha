import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

export default function Chapters({ content = DEFAULT_HOME_CONTENT }) {
  return (
    <>
      <section className="chap B" data-c="0">
        <div className="eyebrow">{content.hero_eyebrow}</div>
        <h1>{content.hero_title_line1}<br />{content.hero_title_line2}</h1>
      </section>
      <section className="chap mid L" data-c="0.1667">
        <div className="eyebrow">{content.cut_eyebrow}</div>
        <h2>{content.cut_title}</h2>
        <p className="d">{content.cut_body}</p>
      </section>
      <section className="chap mid L cup-chapter" data-c="0.3333" data-cup="true" aria-hidden="true">
        <div className="eyebrow">{content.cup_identity_eyebrow}</div>
        <h2>{content.cup_identity_title}</h2>
        <p className="d">{content.cup_identity_body}</p>
      </section>
      <section className="chap mid R" data-c="0.5">
        <div className="eyebrow">{content.profile_eyebrow}</div>
        <h2>{content.profile_title}</h2>
        <p className="d">{content.profile_body}</p>
      </section>
      <section className="chap mid L cup-chapter" data-c="0.6667" data-cup="true" aria-hidden="true">
        <div className="eyebrow">{content.cup_set_eyebrow}</div>
        <h2>{content.cup_set_title}</h2>
        <p className="d">{content.cup_set_body}</p>
      </section>
      <section className="chap mid L" data-c="0.8333">
        <div className="eyebrow">{content.grip_eyebrow}</div>
        <h2>{content.grip_title}</h2>
        <p className="d">{content.grip_body}</p>
      </section>
      <div id="cut-glint" aria-hidden="true"></div>

      <div id="z">Z 0.00</div>
      <button className="scroll-cue" type="button" hidden>
        {content.scroll_cue}
        <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3v16m-6-6 6 6 6-6" /></svg>
      </button>
    </>
  )
}

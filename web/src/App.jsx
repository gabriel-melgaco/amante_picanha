import SvgDefs from './components/SvgDefs.jsx'
import Backdrop from './components/Backdrop.jsx'
import KnifeScene from './components/KnifeScene.jsx'
import Nav from './components/Nav.jsx'
import Socials from './components/Socials.jsx'
import Chapters from './components/Chapters.jsx'
import Catalog from './components/Catalog.jsx'

export default function App() {
  return (
    <>
      <SvgDefs />
      <Backdrop />
      <KnifeScene />
      <Nav />
      <Socials />
      <Chapters />
      <main id="story" />
      <Catalog />
    </>
  )
}

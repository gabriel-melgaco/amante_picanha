import { useEffect, useState } from 'react'
import BackToTop from '../components/BackToTop.jsx'
import Backdrop from '../components/Backdrop.jsx'
import Catalog from '../components/Catalog.jsx'
import Chapters from '../components/Chapters.jsx'
import HashScroller from '../components/HashScroller.jsx'
import KnifeScene from '../components/KnifeScene.jsx'
import Loader from '../components/Loader.jsx'
import Socials from '../components/Socials.jsx'

export default function HomePage({
  products,
  status,
  retry,
  search,
  categories,
  categoriesStatus,
  retryCategories,
}) {
  const [sceneReady, setSceneReady] = useState(false)
  const [loaderGone, setLoaderGone] = useState(false)

  useEffect(() => {
    if (!sceneReady || loaderGone) return
    const timer = setTimeout(() => setLoaderGone(true), 300)
    return () => clearTimeout(timer)
  }, [sceneReady, loaderGone])

  return (
    <>
      {!loaderGone && <Loader hiding={sceneReady} />}
      <Backdrop />
      <KnifeScene onReady={() => setSceneReady(true)} />
      <Socials />
      <Chapters />
      <HashScroller
        ready={status === 'success' && categoriesStatus === 'success'}
      />
      <main id="story" />
      <Catalog
        products={products}
        status={status}
        retry={retry}
        searchHit={search?.result}
        categories={categories}
        categoriesStatus={categoriesStatus}
        retryCategories={retryCategories}
      />
      <BackToTop />
    </>
  )
}

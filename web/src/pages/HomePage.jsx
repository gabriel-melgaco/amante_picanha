import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import BackToTop from '../components/BackToTop.jsx'
import Backdrop from '../components/Backdrop.jsx'
import Catalog from '../components/Catalog.jsx'
import Chapters from '../components/Chapters.jsx'
import Collection from '../components/Collection.jsx'
import HashScroller from '../components/HashScroller.jsx'
import KnifeScene from '../components/KnifeScene.jsx'
import Loader from '../components/Loader.jsx'
import Socials from '../components/Socials.jsx'
import { featuredProducts } from '../lib/catalog.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

export default function HomePage({
  products,
  status,
  retry,
  search,
  categories,
  categoriesStatus,
  retryCategories,
  homeContent = DEFAULT_HOME_CONTENT,
}) {
  const [sceneReady, setSceneReady] = useState(false)
  const [loaderGone, setLoaderGone] = useState(false)
  const location = useLocation()
  const featured = featuredProducts(products)
  const catalogHit = location.state?.catalogHit ?? search?.result ?? null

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
      <Socials content={homeContent} />
      <Chapters content={homeContent} />
      <HashScroller
        ready={status === 'success' && categoriesStatus === 'success'}
      />
      <main id="story" />
      {status === 'success' && featured.length > 0 && (
        <Collection
          slug="destaques"
          title={homeContent.featured_title}
          titleField="featured_title"
          products={featured}
          searchHit={catalogHit}
          content={homeContent}
        />
      )}
      <Catalog
        products={products}
        status={status}
        retry={retry}
        searchHit={catalogHit}
        categories={categories}
        categoriesStatus={categoriesStatus}
        retryCategories={retryCategories}
        content={homeContent}
      />
      <BackToTop />
    </>
  )
}

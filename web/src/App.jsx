import { useCallback, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import SvgDefs from './components/SvgDefs.jsx'
import Nav from './components/Nav.jsx'
import AudienceTracker from './components/AudienceTracker.jsx'
import CartDialog from './components/CartDialog.jsx'
import { HomeContentEditorProvider } from './components/HomeContentEditor.jsx'
import { CartProvider } from './lib/CartContext.jsx'
import { searchProducts } from './lib/search.js'
import { mocksEnabled } from './api/products.js'
import { useProducts } from './hooks/useProducts.js'
import { useCategories } from './hooks/useCategories.js'
import { useHomeContent } from './hooks/useHomeContent.js'
import { AuthProvider } from './auth/AuthContext.jsx'
import { useAuth } from './auth/useAuth.js'
import HomePage from './pages/HomePage.jsx'
import ListingDetail from './pages/ListingDetail.jsx'
import AccountLogin from './pages/AccountLogin.jsx'
import AccountSignup from './pages/AccountSignup.jsx'
import VerifyEmail from './pages/VerifyEmail.jsx'
import VerifyEmailKey from './pages/VerifyEmailKey.jsx'
import PasswordReset from './pages/PasswordReset.jsx'
import PasswordResetKey from './pages/PasswordResetKey.jsx'
import AccountHome from './pages/AccountHome.jsx'
import CustomerData from './pages/CustomerData.jsx'
import Addresses from './pages/Addresses.jsx'
import Management from './pages/Management.jsx'
import GoogleReturn from './pages/GoogleReturn.jsx'
import Checkout, { CheckoutRedirect } from './pages/Checkout.jsx'
import AccountPanel from './components/AccountPanel.jsx'
import Orders from './pages/Orders.jsx'
import OrderDetail from './pages/OrderDetail.jsx'

const HOME_ACCESS_ERROR_KINDS = new Set([
  'anonymous',
  'denied',
  'forbidden',
  'verification_required',
  'inactive',
])

function HomeRoute({
  products,
  status,
  retry,
  search,
  categories,
  categoriesStatus,
  retryCategories,
}) {
  const {
    status: authStatus,
    user,
    capabilities,
    refresh,
  } = useAuth()
  const canEdit = (
    authStatus === 'authenticated'
    && capabilities?.can_access_admin === true
  )
  const identity = authStatus === 'authenticated' ? user?.id ?? null : null
  const home = useHomeContent('home', { canEdit, identity })
  const onSessionExpired = useCallback(() => {
    refresh({ quiet: true })
  }, [refresh])

  useEffect(() => {
    if (canEdit && HOME_ACCESS_ERROR_KINDS.has(home.errorKind)) {
      refresh({ quiet: true })
    }
  }, [canEdit, home.errorKind, refresh])

  return (
    <HomeContentEditorProvider
      canEdit={canEdit}
      version={home.version}
      status={home.status}
      errorKind={home.errorKind}
      saving={home.saving}
      identity={identity}
      content={home.content}
      saveFields={home.saveFields}
      reload={home.reload}
      onSessionExpired={onSessionExpired}
    >
      <HomePage
        products={products}
        status={status}
        retry={retry}
        search={search}
        categories={categories}
        categoriesStatus={categoriesStatus}
        retryCategories={retryCategories}
        homeContent={home.content}
      />
    </HomeContentEditorProvider>
  )
}

export default function App() {
  const { products, status, retry } = useProducts()
  const mockCatalog = mocksEnabled()
  const [search, setSearch] = useState(null)
  const [accountOpen, setAccountOpen] = useState(false)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const normalizedPath = pathname.replace(/\/+$/, '')
  const adminRoute = (
    normalizedPath === '/management'
    || normalizedPath.startsWith('/management/')
  )
  const {
    categories,
    status: categoriesStatus,
    retry: retryCategories,
  } = useCategories(adminRoute ? null : pathname)

  useEffect(() => {
    if (adminRoute) return undefined
    function handleVisibility() {
      if (document.visibilityState === 'visible') retryCategories()
    }
    document.addEventListener('visibilitychange', handleVisibility)
    return () => document.removeEventListener('visibilitychange', handleVisibility)
  }, [adminRoute, retryCategories])

  function handleSearch(query) {
    if (!query.trim()) return
    navigate('/')
    setSearch({
      query,
      result: searchProducts(products, categories, query),
    })
  }

  // With the listings catalog, legacy cart slugs are kept untouched:
  // no automatic migration and no pruning until an explicit decision.
  return (
    <CartProvider products={products} productsLoaded={status === 'success' && mockCatalog}>
      <AuthProvider>
        <AudienceTracker />
        <SvgDefs />
        {!adminRoute && (
          <Nav
            onSearch={handleSearch}
            search={search}
            onOpenAccount={() => setAccountOpen(true)}
            categories={categories}
            categoriesStatus={categoriesStatus}
          />
        )}
        <Routes>
          <Route
            path="/"
            element={(
              <HomeRoute
                products={products}
                status={status}
                retry={retry}
                search={search}
                categories={categories}
                categoriesStatus={categoriesStatus}
                retryCategories={retryCategories}
              />
            )}
          />
          <Route path="/produto/:slug" element={<ListingDetail />} />
          <Route path="/account/login" element={<AccountLogin />} />
          <Route path="/account/signup" element={<AccountSignup />} />
          <Route path="/account/verify-email" element={<VerifyEmail />} />
          <Route path="/account/verify-email/:key" element={<VerifyEmailKey />} />
          <Route path="/account/password/reset" element={<PasswordReset />} />
          <Route path="/account/password/reset/key/:key" element={<PasswordResetKey />} />
          <Route path="/account/google/return/login" element={<GoogleReturn flow="login" />} />
          <Route path="/account/google/return/connect" element={<GoogleReturn flow="connect" />} />
          <Route path="/account" element={<AccountHome />} />
          <Route path="/account/customer" element={<CustomerData />} />
          <Route path="/account/addresses" element={<Addresses />} />
          <Route path="/account/orders" element={<Orders />} />
          <Route path="/account/orders/:orderId" element={<OrderDetail />} />
          <Route
            path="/checkout"
            element={<Checkout catalogStatus={status} onRetryCatalog={retry} />}
          />
          <Route path="/pre-checkout" element={<CheckoutRedirect />} />
          <Route path="/management" element={<Management />} />
          <Route path="/management/categories" element={<Management />} />
          <Route path="/management/products" element={<Management />} />
          <Route path="/management/listings" element={<Management />} />
          <Route path="/management/shipping" element={<Management />} />
          <Route path="/management/orders" element={<Management />} />
<Route path="/management/clients" element={<Management />} />
          <Route path="/management/payments" element={<Management />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        <CartDialog status={status} onRetry={retry} />
        <AccountPanel open={accountOpen} onClose={() => setAccountOpen(false)} />
      </AuthProvider>
    </CartProvider>
  )
}

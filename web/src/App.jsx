import { useState } from 'react'
import { Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import SvgDefs from './components/SvgDefs.jsx'
import Nav from './components/Nav.jsx'
import CartDialog from './components/CartDialog.jsx'
import { CartProvider } from './lib/CartContext.jsx'
import { searchProducts } from './lib/search.js'
import { useProducts } from './hooks/useProducts.js'
import { AuthProvider } from './auth/AuthContext.jsx'
import HomePage from './pages/HomePage.jsx'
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
import PreCheckout from './pages/PreCheckout.jsx'
import AccountPanel from './components/AccountPanel.jsx'

export default function App() {
  const { products, status, retry } = useProducts()
  const [search, setSearch] = useState(null)
  const [accountOpen, setAccountOpen] = useState(false)
  const navigate = useNavigate()

  function handleSearch(query) {
    if (!query.trim()) return
    navigate('/')
    setSearch({ query, result: searchProducts(products, query) })
  }

  return (
    <CartProvider products={products} productsLoaded={status === 'success'}>
      <AuthProvider>
        <SvgDefs />
        <Nav onSearch={handleSearch} search={search} onOpenAccount={() => setAccountOpen(true)} />
        <Routes>
          <Route
            path="/"
            element={<HomePage products={products} status={status} retry={retry} search={search} />}
          />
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
          <Route
            path="/pre-checkout"
            element={<PreCheckout catalogStatus={status} onRetryCatalog={retry} />}
          />
          <Route path="/management" element={<Management />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        <CartDialog status={status} onRetry={retry} />
        <AccountPanel open={accountOpen} onClose={() => setAccountOpen(false)} />
      </AuthProvider>
    </CartProvider>
  )
}

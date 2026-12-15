import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'

export default function LoginPage() {
  const [params] = useSearchParams()
  const error = useMemo(() => {
    const raw = params.get('error')
    return raw ? raw.trim() : null
  }, [params])

  return (
    <div className="login">
      <div className="login-card landing">
        <p className="brand-mark">Auction ETL</p>
        <h1>Private collector review</h1>
        <p>
          Sales from Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat — in one
          warehouse you control.
        </p>
        <p className="muted">
          Sign in or create an account with Yahoo to open your listings, shelf,
          tracked artists, and refresh history.
        </p>
        {error ? <p className="error">{error}</p> : null}
        <a className="btn primary" href="/api/auth/login">
          Sign in or create account
        </a>
        <p className="muted small">
          Local Yahoo login returns to https://localhost:8501/oauth2callback.
          Open this UI at https://localhost:8501 so the callback host matches.
        </p>
      </div>
    </div>
  )
}

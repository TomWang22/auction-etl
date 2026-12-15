import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  message: string | null
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { message: null }

  static getDerivedStateFromError(error: Error): State {
    return { message: error.message || 'Something went wrong.' }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Auction ETL UI error', error, info.componentStack)
  }

  render() {
    if (this.state.message) {
      return (
        <div className="boot">
          <h1>Auction ETL hit a UI error</h1>
          <p className="error">{this.state.message}</p>
          <p className="muted">
            Try a hard refresh. If it keeps happening, open the browser console and share the
            stack.
          </p>
          <button className="btn primary" type="button" onClick={() => this.setState({ message: null })}>
            Try again
          </button>
        </div>
      )
    }
    return this.props.children
  }
}

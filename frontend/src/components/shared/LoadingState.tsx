import { Loader } from '../ui/Loader'

export function LoadingState({ message = 'Loading...' }: { message?: string }) {
  return <Loader message={message} />
}

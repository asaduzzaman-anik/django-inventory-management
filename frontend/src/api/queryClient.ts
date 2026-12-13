import { QueryClient } from "@tanstack/react-query"

function httpStatus(error: unknown) {
  return (error as { response?: { status?: number } }).response?.status
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Retry once for network and server errors; 4xx answers will not change on retry.
      retry: (failureCount, error) => {
        const status = httpStatus(error)
        if (status !== undefined && status >= 400 && status < 500) return false
        return failureCount < 1
      },
      refetchOnWindowFocus: false,
    },
  },
})

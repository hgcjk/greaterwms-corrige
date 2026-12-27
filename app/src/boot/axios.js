import { boot } from 'quasar/wrappers'
import axios from 'axios'

let onInvalidToken = () => {}

export function getBusinessError (data) {
  if (!data || typeof data !== 'object') return null
  const rawDetail = data.detail || data.Detail
  const hasErrorDetail = rawDetail && String(rawDetail).toLowerCase() !== 'success'
  if (!hasErrorDetail && !(data.status_code >= 400)) return null
  let message = rawDetail
  if (!hasErrorDetail) {
    message = Object.keys(data)
      .filter(key => key !== 'status_code')
      .map(key => key + ': ' + [].concat(data[key]).join(' '))
      .join('; ')
  }
  if (data.error_code === 'token_invalid') onInvalidToken()
  return { ...data, detail: message || 'Request Failed', isBusinessError: true }
}

axios.interceptors.request.use(
  function (config) {
    if (typeof window !== 'undefined' && window.localStorage) {
      const sessionToken = window.localStorage.getItem('pda_auth_token')
      if (sessionToken && config.headers && config.headers.token) {
        config.headers.token = sessionToken
      }
    }
    return config
  },
  function (error) {
    return Promise.reject(error)
  }
)

axios.interceptors.response.use(
  function (response) {
    const businessError = getBusinessError(response && response.data)
    if (businessError) {
      return Promise.reject(businessError)
    }
    return response
  },
  function (error) {
    return Promise.reject(error)
  }
)

export default boot(({ app, store, router }) => {
  // 令牌过期：退出登录并回到登录页
  onInvalidToken = () => {
    if (store.state.loginauth.authin !== '0') {
      store.commit('loginauth/loginAuth', '0')
      router.push({ name: 'login' })
    }
  }
  // 退出登录时让服务器上的令牌也失效
  store.subscribe((mutation) => {
    if (mutation.type !== 'loginauth/loginAuth' || mutation.payload !== '0') return
    const token = window.localStorage.getItem('pda_auth_token')
    if (!token) return
    window.localStorage.removeItem('pda_auth_token')
    axios.post(store.state.settings.server + '/login/logout/', {}, { headers: { token } }).catch(() => {})
  })
  app.config.globalProperties.$axios = axios
})

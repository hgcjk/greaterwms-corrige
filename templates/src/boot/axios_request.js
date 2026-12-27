import Vue from 'vue'
import axios from 'axios'
import { SessionStorage, LocalStorage, Notify, Loading } from 'quasar'
import { i18n } from './i18n'
import Bus from './bus.js'

function getBaseUrl (name) {
  const xhr = new XMLHttpRequest()
  const okStatus = document.location.protocol === 'file:' ? 0 : 200
  xhr.open('GET', '../../statics/' + name, false)
  xhr.overrideMimeType('text/html; charset=utf-8')
  xhr.send(null)
  return xhr.status === okStatus ? xhr.responseText : null
}

const baseurl = getBaseUrl('baseurl.txt')

// openid 只是仓库编号，不能当登录凭证（issues/018）
function getAuthToken () {
  return LocalStorage.getItem('auth_token') || ''
}

// 令牌过期或失效：清掉登录状态，弹出登录框
function handleInvalidToken () {
  if (!LocalStorage.has('auth') && !LocalStorage.has('auth_token')) return
  LocalStorage.remove('auth')
  LocalStorage.remove('auth_token')
  SessionStorage.remove('axios_check')
  Bus.$emit('needLogin', true)
}

// 后端出错时 HTTP 状态码也是 200，真正的错误码在返回内容的 status_code 里。
// 这里把它转成 Promise 失败，页面才会走 .catch，不会再弹"成功"（issues/007）
function getBusinessError (data) {
  if (!data || typeof data !== 'object') return null
  const rawDetail = data.detail || data.Detail
  const hasDetail = rawDetail && String(rawDetail).toLowerCase() !== 'success'
  if (!hasDetail && !(data.status_code >= 400)) return null
  let message = rawDetail
  if (!hasDetail) {
    message = Object.keys(data)
      .filter(key => key !== 'status_code')
      .map(key => key + ': ' + [].concat(data[key]).join(' '))
      .join('; ')
  }
  if (data.error_code === 'token_invalid') handleInvalidToken()
  return { ...data, detail: message, isBusinessError: true }
}

// 没有写 .catch 的请求，在这里统一弹出错误，避免静默失败
window.addEventListener('unhandledrejection', event => {
  if (event.reason && event.reason.isBusinessError) {
    event.preventDefault()
    Notify.create({
      message: event.reason.detail,
      icon: 'close',
      color: 'negative'
    })
  }
})

const axiosInstance = axios.create({
  baseURL: baseurl,
})

const axiosInstanceVersion = axios.create({
  baseURL: baseurl,
})

const axiosInstanceAuth = axios.create({
  baseURL: baseurl,
})

const axiosInstanceAuthScan = axios.create({
  baseURL: baseurl,
})

var lang = LocalStorage.getItem('lang')
if (LocalStorage.has('lang')) {
  lang = lang || 'en-US'
} else {
  LocalStorage.set('lang', 'en-US')
  lang = 'en-US'
}

const axiosFile = axios.create({
  baseURL: baseurl,
})

axiosInstanceAuth.interceptors.request.use(
  function (config) {
    const auth = LocalStorage.getItem('auth')
    const login = SessionStorage.getItem('axios_check')
    if (auth || login) {
      config.headers.post['Content-Type'] = 'application/json, charset="utf-8"'
      config.headers.patch['Content-Type'] = 'application/json, charset="utf-8"'
      config.headers.put['Content-Type'] = 'application/json, charset="utf-8"'
      config.headers.token = getAuthToken()
      config.headers.operator = LocalStorage.getItem('login_id')
      config.headers.language = lang
      if (config.method === 'post' || config.method === 'patch' || config.method === 'put' || config.method === 'delete') {
        Loading.show()
      }
      return config
    } else {
      Loading.hide()
      Bus.$emit('needLogin', true)
    }
  },
  function (error) {
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstanceAuth.interceptors.response.use(
  function (response) {
    const businessError = getBusinessError(response.data)
    if (businessError) {
      Loading.hide()
      return Promise.reject(businessError)
    }
    if (response.data.results) {
      var sslcheck = baseurl.split(':')
      if (response.data.next !== null) {
        if (sslcheck.length === 2) {
          var nextlinkcheck = (response.data.next).toString().split(sslcheck[1])
          response.data.next = nextlinkcheck[1]
        } else {
          var nextlinkcheck1 = (response.data.next).toString().split(sslcheck[1] + ':' + sslcheck[2])
          response.data.next = nextlinkcheck1[1]
        }
      } else {
        response.data.next = null
      }
      if (response.data.previous !== null) {
        if (sslcheck.length === 2) {
          var previouslinkcheck = (response.data.previous).toString().split(sslcheck[1])
          response.data.previous = previouslinkcheck[1]
        } else {
          var previouslinkcheck1 = (response.data.previous).toString().split(sslcheck[1] + ':' + sslcheck[2])
          response.data.previous = previouslinkcheck1[1]
        }
      } else {
        response.data.previous = null
      }
      Loading.hide()
      return response.data
    }
    Loading.hide()
    return response.data
  },
  function (error) {
    const defaultNotify = {
      message: i18n.t('notice.unknow_error'),
      icon: 'close',
      color: 'negative',
      timeout: 1500
    }
    if (error.code === 'ECONNABORTED' || error.message.indexOf('timeout') !== -1 || error.message === 'Network Error') {
      defaultNotify.message = i18n.t('notice.network_error')
      Notify.create(defaultNotify)
      Loading.hide()
      return Promise.reject(error)
    }
    switch (error.response.status) {
      case 400:
        defaultNotify.message = i18n.t('notice.400')
        Notify.create(defaultNotify)
        break
      case 401:
        defaultNotify.message = i18n.t('notice.401')
        Notify.create(defaultNotify)
        break
      case 403:
        defaultNotify.message = i18n.t('notice.403')
        Notify.create(defaultNotify)
        break
      case 404:
        defaultNotify.message = i18n.t('notice.404')
        Notify.create(defaultNotify)
        break
      case 405:
        defaultNotify.message = i18n.t('notice.405')
        Notify.create(defaultNotify)
        break
      case 408:
        defaultNotify.message = i18n.t('notice.408')
        Notify.create(defaultNotify)
        break
      case 409:
        defaultNotify.message = i18n.t('notice.409')
        Notify.create(defaultNotify)
        break
      case 410:
        defaultNotify.message = i18n.t('notice.410')
        Notify.create(defaultNotify)
        break
      case 500:
        defaultNotify.message = i18n.t('notice.500')
        Notify.create(defaultNotify)
        break
      case 501:
        defaultNotify.message = i18n.t('notice.501')
        Notify.create(defaultNotify)
        break
      case 502:
        defaultNotify.message = i18n.t('notice.502')
        Notify.create(defaultNotify)
        break
      case 503:
        defaultNotify.message = i18n.t('notice.503')
        Notify.create(defaultNotify)
        break
      case 504:
        defaultNotify.message = i18n.t('notice.504')
        Notify.create(defaultNotify)
        break
      case 505:
        defaultNotify.message = i18n.t('notice.505')
        Notify.create(defaultNotify)
        break
      default:
        Notify.create(defaultNotify)
        break
    }
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstanceAuthScan.interceptors.request.use(
  function (config) {
    const auth = LocalStorage.getItem('auth')
    const login = SessionStorage.getItem('axios_check')
    if (auth || login) {
      config.headers.post['Content-Type'] = 'application/json, charset="utf-8"'
      config.headers.patch['Content-Type'] = 'application/json, charset="utf-8"'
      config.headers.put['Content-Type'] = 'application/json, charset="utf-8"'
      config.headers.token = getAuthToken()
      config.headers.operator = LocalStorage.getItem('login_id')
      config.headers.language = lang
      if (config.method === 'post' || config.method === 'patch' || config.method === 'put' || config.method === 'delete') {
        Loading.show()
      }
      return config
    } else {
      Loading.hide()
      Bus.$emit('needLogin', true)
    }
  },
  function (error) {
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstanceAuthScan.interceptors.response.use(
  function (response) {
    const businessError = getBusinessError(response.data)
    if (businessError) {
      Loading.hide()
      return Promise.reject(businessError)
    }
    if (response.data.results) {
      var sslcheck = baseurl.split(':')
      if (response.data.next !== null) {
        if (sslcheck.length === 2) {
          var nextlinkcheck = (response.data.next).toString().split(sslcheck[1])
          response.data.next = nextlinkcheck[1]
        } else {
          var nextlinkcheck1 = (response.data.next).toString().split(sslcheck[1] + ':' + sslcheck[2])
          response.data.next = nextlinkcheck1[1]
        }
      } else {
        response.data.next = null
      }
      if (response.data.previous !== null) {
        if (sslcheck.length === 2) {
          var previouslinkcheck = (response.data.previous).toString().split(sslcheck[1])
          response.data.previous = previouslinkcheck[1]
        } else {
          var previouslinkcheck1 = (response.data.previous).toString().split(sslcheck[1] + ':' + sslcheck[2])
          response.data.previous = previouslinkcheck1[1]
        }
      } else {
        response.data.previous = null
      }
      Loading.hide()
      return response.data
    }
    Loading.hide()
    return response.data
  },
  function (error) {
    const defaultNotify = {
      message: i18n.t('notice.unknow_error'),
      icon: 'close',
      color: 'negative',
      timeout: 1500
    }
    if (error.code === 'ECONNABORTED' || error.message.indexOf('timeout') !== -1 || error.message === 'Network Error') {
      defaultNotify.message = i18n.t('notice.network_error')
      Notify.create(defaultNotify)
      Loading.hide()
      return Promise.reject(error)
    }
    switch (error.response.status) {
      case 400:
        defaultNotify.message = i18n.t('notice.400')
        Notify.create(defaultNotify)
        break
      case 401:
        defaultNotify.message = i18n.t('notice.401')
        Notify.create(defaultNotify)
        break
      case 403:
        defaultNotify.message = i18n.t('notice.403')
        Notify.create(defaultNotify)
        break
      case 404:
        defaultNotify.message = i18n.t('notice.404')
        Notify.create(defaultNotify)
        break
      case 405:
        defaultNotify.message = i18n.t('notice.405')
        Notify.create(defaultNotify)
        break
      case 408:
        defaultNotify.message = i18n.t('notice.408')
        Notify.create(defaultNotify)
        break
      case 409:
        defaultNotify.message = i18n.t('notice.409')
        Notify.create(defaultNotify)
        break
      case 410:
        defaultNotify.message = i18n.t('notice.410')
        Notify.create(defaultNotify)
        break
      case 500:
        defaultNotify.message = i18n.t('notice.500')
        Notify.create(defaultNotify)
        break
      case 501:
        defaultNotify.message = i18n.t('notice.501')
        Notify.create(defaultNotify)
        break
      case 502:
        defaultNotify.message = i18n.t('notice.502')
        Notify.create(defaultNotify)
        break
      case 503:
        defaultNotify.message = i18n.t('notice.503')
        Notify.create(defaultNotify)
        break
      case 504:
        defaultNotify.message = i18n.t('notice.504')
        Notify.create(defaultNotify)
        break
      case 505:
        defaultNotify.message = i18n.t('notice.505')
        Notify.create(defaultNotify)
        break
      default:
        Notify.create(defaultNotify)
        break
    }
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstance.interceptors.request.use(
  function (config) {
    config.headers.post['Content-Type'] = 'application/json, charset="utf-8"'
    config.headers.language = lang
    if (config.method === 'post' || config.method === 'patch' || config.method === 'put' || config.method === 'delete') {
        Loading.show()
      }
    return config
  },
  function (error) {
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstance.interceptors.response.use(
  function (response) {
    const businessError = getBusinessError(response.data)
    if (businessError) {
      Loading.hide()
      return Promise.reject(businessError)
    }
    Loading.hide()
    return response.data
  },
  function (error) {
    const defaultNotify = {
      message: i18n.t('notice.network_error'),
      icon: 'close',
      color: 'negative',
      timeout: 1500
    }
    if (error.code === 'ECONNABORTED' || error.message.indexOf('timeout') !== -1 || error.message === 'Network Error') {
      defaultNotify.message = i18n.t('notice.network_error')
      Notify.create(defaultNotify)
      Loading.hide()
      return Promise.reject(error)
    }
    switch (error.response.status) {
      case 400:
        defaultNotify.message = i18n.t('notice.400')
        Notify.create(defaultNotify)
        break
      case 401:
        defaultNotify.message = i18n.t('notice.401')
        Notify.create(defaultNotify)
        break
      case 403:
        defaultNotify.message = i18n.t('notice.403')
        Notify.create(defaultNotify)
        break
      case 404:
        defaultNotify.message = i18n.t('notice.404')
        Notify.create(defaultNotify)
        break
      case 405:
        defaultNotify.message = i18n.t('notice.405')
        Notify.create(defaultNotify)
        break
      case 408:
        defaultNotify.message = i18n.t('notice.408')
        Notify.create(defaultNotify)
        break
      case 409:
        defaultNotify.message = i18n.t('notice.409')
        Notify.create(defaultNotify)
        break
      case 410:
        defaultNotify.message = i18n.t('notice.410')
        Notify.create(defaultNotify)
        break
      case 500:
        defaultNotify.message = i18n.t('notice.500')
        Notify.create(defaultNotify)
        break
      case 501:
        defaultNotify.message = i18n.t('notice.501')
        Notify.create(defaultNotify)
        break
      case 502:
        defaultNotify.message = i18n.t('notice.502')
        Notify.create(defaultNotify)
        break
      case 503:
        defaultNotify.message = i18n.t('notice.503')
        Notify.create(defaultNotify)
        break
      case 504:
        defaultNotify.message = i18n.t('notice.504')
        Notify.create(defaultNotify)
        break
      case 505:
        defaultNotify.message = i18n.t('notice.505')
        Notify.create(defaultNotify)
        break
      default:
        Notify.create(defaultNotify)
        break
    }
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstanceVersion.interceptors.request.use(
  function (config) {
    const auth = LocalStorage.getItem('auth')
    const login = SessionStorage.getItem('axios_check')
    if (auth || login) {
      if (config.method === 'post' || config.method === 'patch' || config.method === 'put' || config.method === 'delete') {
        Loading.show()
      }
      return config
    } else {
      Loading.hide()
      Bus.$emit('needLogin', true)
    }
  },
  function (error) {
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosInstanceVersion.interceptors.response.use(
  function (response) {
    Loading.hide()
    return response.data
  },
  function (error) {
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosFile.interceptors.request.use(
  function (config) {
    const auth = LocalStorage.getItem('auth')
    const login = SessionStorage.getItem('axios_check')
    if (auth || login) {
      config.headers.get['Content-Type'] = 'application/vnd.ms-excel'
      config.headers.token = getAuthToken()
      config.headers.operator = LocalStorage.getItem('login_id')
      config.headers.language = lang
      if (config.method === 'post' || config.method === 'patch' || config.method === 'put' || config.method === 'delete') {
        Loading.show()
      }
      return config
    } else {
      Loading.hide()
      Bus.$emit('needLogin', true)
    }
  },
  function (error) {
    Loading.hide()
    return Promise.reject(error)
  }
)

axiosFile.interceptors.response.use(
  function (response) {
    const businessError = getBusinessError(response.data)
    if (businessError) {
      Loading.hide()
      return Promise.reject(businessError)
    }
    Loading.hide()
    return response
  },
  function (error) {
    const defaultNotify = {
      message: i18n.t('notice.network_error'),
      icon: 'close',
      color: 'negative',
      timeout: 1500
    }
    if (error.code === 'ECONNABORTED' || error.message.indexOf('timeout') !== -1 || error.message === 'Network Error') {
      defaultNotify.message = i18n.t('notice.network_error')
      Notify.create(defaultNotify)
      Loading.hide()
      return Promise.reject(error)
    }
    switch (error.response.status) {
      case 400:
        defaultNotify.message = i18n.t('notice.400')
        Notify.create(defaultNotify)
        break
      case 401:
        defaultNotify.message = i18n.t('notice.401')
        Notify.create(defaultNotify)
        break
      case 403:
        defaultNotify.message = i18n.t('notice.403')
        Notify.create(defaultNotify)
        break
      case 404:
        defaultNotify.message = i18n.t('notice.404')
        Notify.create(defaultNotify)
        break
      case 405:
        defaultNotify.message = i18n.t('notice.405')
        Notify.create(defaultNotify)
        break
      case 408:
        defaultNotify.message = i18n.t('notice.408')
        Notify.create(defaultNotify)
        break
      case 409:
        defaultNotify.message = i18n.t('notice.409')
        Notify.create(defaultNotify)
        break
      case 410:
        defaultNotify.message = i18n.t('notice.410')
        Notify.create(defaultNotify)
        break
      case 500:
        defaultNotify.message = i18n.t('notice.500')
        Notify.create(defaultNotify)
        break
      case 501:
        defaultNotify.message = i18n.t('notice.501')
        Notify.create(defaultNotify)
        break
      case 502:
        defaultNotify.message = i18n.t('notice.502')
        Notify.create(defaultNotify)
        break
      case 503:
        defaultNotify.message = i18n.t('notice.503')
        Notify.create(defaultNotify)
        break
      case 504:
        defaultNotify.message = i18n.t('notice.504')
        Notify.create(defaultNotify)
        break
      case 505:
        defaultNotify.message = i18n.t('notice.505')
        Notify.create(defaultNotify)
        break
      default:
        Notify.create(defaultNotify)
        break
    }
    Loading.hide()
    return Promise.reject(error)
  }
)

function getauth (url) {
  return axiosInstanceAuth.get(url)
}

function get (url) {
  return axiosInstance.get(url)
}

function versioncheck (url) {
  return axiosInstanceVersion.get(url)
}

function post (url, data) {
  return axiosInstance.post(url, data)
}

function postauth (url, data) {
  return axiosInstanceAuth.post(url, data)
}

function putauth (url, data) {
  return axiosInstanceAuth.put(url, data)
}

function patchauth (url, data) {
  return axiosInstanceAuth.patch(url, data)
}

function deleteauth (url) {
  return axiosInstanceAuth.delete(url)
}

function ViewPrintAuth (url) {
  return axiosInstanceAuth.get(url)
}

function scangetauth (url) {
  return axiosInstanceAuthScan.get(url)
}

function scanpostauth (url, data) {
  return axiosInstanceAuthScan.post(url, data)
}

function getfile (url) {
  return axiosFile.get(url)
}

Vue.prototype.$axios = axios

export { baseurl, get, versioncheck, post, getauth, postauth, putauth, deleteauth, patchauth, ViewPrintAuth, getfile, scangetauth, scanpostauth }

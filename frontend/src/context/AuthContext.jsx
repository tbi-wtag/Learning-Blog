import { createContext, useContext, useState, useEffect } from 'react';
import client from '../api/client';

const AuthContext = createContext();

const parseJwt = (token) => {
  try {
    const base64Url = token.split('.')[1];
    const base64 = base64Url.replace(/-/g, '+').replace(/_/g, '/');
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split('')
        .map((c) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
        .join('')
    );
    return JSON.parse(jsonPayload);
  } catch (e) {
    return null;
  }
};

export const AuthProvider = ({ children }) => {
  const [token, setToken] = useState(localStorage.getItem('token') || null);
  const [user, setUser] = useState(() => (token ? parseJwt(token) : null));

  useEffect(() => {
    if (token) {
      localStorage.setItem('token', token);
      setUser(parseJwt(token));
    } else {
      localStorage.removeItem('token');
      setUser(null);
    }
  }, [token]);

  // On initial page load: if JWT token is missing/expired, check 24-hour Redis cache
  useEffect(() => {
    const cachedUsername = localStorage.getItem('cached_username');
    if (!token && cachedUsername) {
      client
        .post('/auth/auto-login', { username: cachedUsername })
        .then((res) => {
          setToken(res.data.access_token);
        })
        .catch(() => {
          localStorage.removeItem('cached_username');
        });
    }
  }, []);

  const login = async (username, password) => {
    const formData = new FormData();
    formData.append('username', username);
    formData.append('password', password);

    const res = await client.post('/auth/login', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    localStorage.setItem('cached_username', username);
    setToken(res.data.access_token);
  };

  const register = async (username, email, password) => {
    await client.post('/auth/register', { username, email, password });
    await login(username, password);
  };

  const logout = async () => {
    const cachedUsername = localStorage.getItem('cached_username');
    if (cachedUsername) {
      try {
        await client.post('/auth/logout', { username: cachedUsername });
      } catch (e) {
        // Ignore network errors on logout
      }
    }
    localStorage.removeItem('cached_username');
    setToken(null);
  };

  return (
    <AuthContext.Provider value={{ token, user, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
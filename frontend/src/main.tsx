/**
 * SentinelOps 前端应用挂载入口：初始化 React StrictMode 并渲染根组件 App。
 */
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

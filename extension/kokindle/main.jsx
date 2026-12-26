import { App } from './ui/App.jsx';

export function activate(extension) {
  extension.tabs.add({
    id: 'library',
    title: 'KoKindle',
    component: App,
  });
}

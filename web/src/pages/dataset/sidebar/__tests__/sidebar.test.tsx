import { TooltipProvider } from '@/components/ui/tooltip';
import en from '@/locales/en';
import { render, screen } from '@testing-library/react';
import i18n from 'i18next';
import { I18nextProvider, initReactI18next } from 'react-i18next';
import { MemoryRouter, Route, Routes } from 'react-router';
import { DatasetSidebar } from '..';

const testI18n = i18n.createInstance();
testI18n.use(initReactI18next).init({
  lng: 'en',
  resources: { en },
  interpolation: { escapeValue: false },
});

it('links the corpus gaps page of the dataset', () => {
  render(
    <I18nextProvider i18n={testI18n}>
      <MemoryRouter initialEntries={['/dataset/files/kb-1']}>
        <Routes>
          <Route
            path="/dataset/files/:id"
            element={
              <TooltipProvider>
                <DatasetSidebar
                  dataset={{ name: 'DS', avatar: '', create_time: 0 } as never}
                  onCollapse={jest.fn()}
                  onMenuSelect={jest.fn()}
                />
              </TooltipProvider>
            }
          />
        </Routes>
      </MemoryRouter>
    </I18nextProvider>,
  );
  expect(screen.getByRole('link', { name: 'Corpus gaps' })).toHaveAttribute(
    'href',
    '/dataset/corpus-gaps/kb-1',
  );
});

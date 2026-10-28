import { IDataset } from '@/interfaces/database/dataset';
import { createContext } from 'react';

export const DataSetContext = createContext<{
  loading: boolean;
  knowledgeDetails: IDataset;
}>({ loading: false, knowledgeDetails: {} as IDataset });

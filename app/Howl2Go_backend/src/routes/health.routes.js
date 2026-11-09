import { Router } from 'express';
import { getHealthStatus, getLiveness, getReadiness } from '../controllers/health.controller.js';

const router = Router();

router.get('/', getHealthStatus);
router.get('/live', getLiveness);
router.get('/ready', getReadiness);

export default router;

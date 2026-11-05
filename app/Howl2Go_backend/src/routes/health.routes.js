import { Router } from 'express';
import { getHealthStatus, getLiveness } from '../controllers/health.controller.js';

const router = Router();

router.get('/', getHealthStatus);
router.get('/live', getLiveness);

export default router;

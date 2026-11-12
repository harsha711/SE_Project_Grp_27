import { Router } from 'express';
import foodRouter from './food.routes.js';
import userRouter from './user.routes.js';
import cartRouter from './cart.routes.js';

const router = Router();

router.use('/food', foodRouter);
router.use('/users', userRouter);
router.use('/cart', cartRouter);

export default router;

import { Router } from 'express';
import foodRouter from './food.routes.js';
import userRouter from './user.routes.js';
import cartRouter from './cart.routes.js';

const router = Router();

// Routes should answer with res.json. Fault injection only swaps out res.json, so res.send or res.end would skip it.
router.use('/food', foodRouter);
router.use('/users', userRouter);
router.use('/cart', cartRouter);

export default router;

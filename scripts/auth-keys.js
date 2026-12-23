import {randomBytes} from 'node:crypto';
console.log('# Copy these values to your private .env. Do not commit them.');
console.log('JWT_SECRET='+randomBytes(48).toString('base64url'));
console.log('JWT_REFRESH_SECRET='+randomBytes(48).toString('base64url'));
console.log('AUTH_ENCRYPTION_KEY='+randomBytes(32).toString('base64'));

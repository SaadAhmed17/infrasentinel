import { IsEmail } from 'class-validator';

/** Body of "resend verification email" and "forgot password". */
export class EmailAddressDto {
  @IsEmail()
  email: string;
}

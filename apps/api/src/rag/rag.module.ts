import { Module } from '@nestjs/common';
import { RagService } from './rag.service';
import { RagController } from './rag.controller';
import { ConversationsService } from './conversations.service';

@Module({
  providers: [RagService, ConversationsService],
  controllers: [RagController],
  exports: [RagService],
})
export class RagModule {}

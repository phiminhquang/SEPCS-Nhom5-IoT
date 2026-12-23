import { photoSchema } from "../validators/schemas.js";
export function createPhotoStore() {
  const photos = new Map();
  return {
    ingest(value) {
      const { error, value: photo } = photoSchema
        .required()
        .validate(value, { convert: false });
      if (error) return false;
      if (photo.cleared) photos.delete(photo.slotId);
      else photos.set(photo.slotId, photo);
      return true;
    },
    list() {
      return [...photos.values()];
    },
  };
}
export const cameraPhotoModel = createPhotoStore();
